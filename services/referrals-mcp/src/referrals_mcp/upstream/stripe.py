"""Stripe, which takes the payments for credits. The server never sees a card: a client pays in
Stripe Checkout, and an automatic top-up names the card by Stripe's id.

Stripe is told a top-up's own random id, the number of credits and the price, never a client id.
"""

from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from enum import StrEnum
import hashlib
import hmac
from http import HTTPStatus
import time
from typing import ClassVar, Self

import httpx2
from mcp_configs import shared_config
from mcp_configs.hosts import LOCAL_HOSTS
from pydantic import AnyHttpUrl
from pydantic import BaseModel
from pydantic import Field
from pydantic import model_validator
from pydantic import SecretStr
from pydantic import ValidationError
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict

_API_URL = AnyHttpUrl("https://api.stripe.com")
# Stripe shapes its answers and events by it, so the webhook endpoint is made with it too.
_API_VERSION = "2025-06-30.basil"
_TOP_UP = "top_up_id"
_WEBHOOK_TOLERANCE_SECONDS = 300
_MAX_ATTEMPTS = 3


class StripeMode(StrEnum):
    # Stripe's test mode: its test cards pay, and no money moves.
    TEST = "test"
    LIVE = "live"


class StripeSettings(BaseSettings):
    """The mode is named besides the key it has to match, so a live key never ends up in a test
    deployment by mistake, nor the other way round.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("STRIPE_")

    mode: StripeMode = StripeMode.TEST
    # sk_test_… or sk_live_…, or a restricted key, rk_….
    secret_key: SecretStr = Field(min_length=1)
    # whsec_…, of the endpoint <MCP_BASE_URL>/stripe/webhook.
    webhook_secret: SecretStr = Field(min_length=1)
    # Only to stand in for Stripe on a developer's machine.
    api_url: AnyHttpUrl = _API_URL
    timeout_seconds: float = Field(default=10, gt=0, le=60)

    @model_validator(mode="after")
    def _key_of_the_mode(self) -> Self:
        prefixes = (f"sk_{self.mode}_", f"rk_{self.mode}_")
        if not self.secret_key.get_secret_value().startswith(prefixes):
            raise ValueError(f"STRIPE_SECRET_KEY is not a key of STRIPE_MODE={self.mode}")
        return self

    @model_validator(mode="after")
    def _stripe_itself(self) -> Self:
        if self.api_url != _API_URL and (
            self.mode is StripeMode.LIVE or self.api_url.host not in LOCAL_HOSTS
        ):
            raise ValueError("STRIPE_API_URL only names a fake Stripe on loopback, in test mode")
        return self


class StripeError(Exception):
    """Stripe did not do what was asked. Its message never quotes Stripe's answer, which may
    name the customer or the card.
    """

    def __init__(self, status_code: int | None) -> None:
        super().__init__(f"Stripe answered {status_code or 'nothing'}")
        self.status_code: int | None = status_code


class StripeRefusedError(StripeError):
    """The payment was refused, and asking again would not change it."""


class PaymentIntent(BaseModel):
    id: str
    status: str
    amount: int
    currency: str
    livemode: bool
    customer: str | None = None
    payment_method: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)

    @property
    def top_up_id(self) -> str | None:
        return self.metadata.get(_TOP_UP)


class CheckoutSession(BaseModel):
    id: str
    status: str | None = None
    # Where the client pays, while the session is open.
    url: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    # An id unless the call expanded it.
    payment_intent: PaymentIntent | str | None = None

    @property
    def top_up_id(self) -> str | None:
        return self.metadata.get(_TOP_UP)


class StripeEvent(BaseModel):
    """What Stripe reports to the webhook; `data.object` is read by the event's `type`."""

    class Data(BaseModel):
        object: dict[str, object]

    type: str
    livemode: bool
    data: Data


class Stripe:
    def __init__(self, settings: StripeSettings, http: httpx2.AsyncClient) -> None:
        self._settings: StripeSettings = settings
        self._http: httpx2.AsyncClient = http

    @property
    def mode(self) -> StripeMode:
        return self._settings.mode

    async def open_checkout(
        self,
        *,
        top_up_id: str,
        product: str,
        amount: int,
        currency: str,
        save_card: bool,
        return_url: str,
        cancel_url: str,
    ) -> CheckoutSession:
        """Opens a page of Stripe's on which the client pays for the top-up by card."""
        fields = {
            "mode": "payment",
            "payment_method_types[0]": "card",
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": currency,
            "line_items[0][price_data][unit_amount]": str(amount),
            "line_items[0][price_data][product_data][name]": product,
            f"metadata[{_TOP_UP}]": top_up_id,
            f"payment_intent_data[metadata][{_TOP_UP}]": top_up_id,
            "success_url": return_url,
            "cancel_url": cancel_url,
        }
        if save_card:
            fields |= {
                "customer_creation": "always",
                "payment_intent_data[setup_future_usage]": "off_session",
            }
        answer = await self._request(
            "POST", "/v1/checkout/sessions", fields, idempotency_key=f"checkout-{top_up_id}"
        )
        return _read(CheckoutSession, answer)

    async def checkout(self, session_id: str) -> CheckoutSession:
        path = f"/v1/checkout/sessions/{session_id}?expand[]=payment_intent"
        return _read(CheckoutSession, await self._request("GET", path))

    async def charge_saved_card(
        self, *, top_up_id: str, amount: int, currency: str, customer: str, payment_method: str
    ) -> PaymentIntent:
        """Charges the saved card while the client is away. Called again for the same top-up,
        Stripe answers with the first charge rather than make another.
        """
        answer = await self._request(
            "POST",
            "/v1/payment_intents",
            {
                "amount": str(amount),
                "currency": currency,
                "customer": customer,
                "payment_method": payment_method,
                "payment_method_types[0]": "card",
                "off_session": "true",
                "confirm": "true",
                f"metadata[{_TOP_UP}]": top_up_id,
            },
            idempotency_key=f"recharge-{top_up_id}",
        )
        return _read(PaymentIntent, answer)

    async def delete_customer(self, customer: str) -> None:
        """Deletes the customer and with it the saved card. One already gone is no error."""
        try:
            _ = await self._request("DELETE", f"/v1/customers/{customer}")
        except StripeError as error:
            if error.status_code != HTTPStatus.NOT_FOUND:
                raise

    def read_event(self, body: bytes, signature: str) -> StripeEvent | None:
        """The event in a webhook call, or None for one Stripe did not sign, or signed too long
        ago or in the other mode.
        """
        parts = [part.partition("=") for part in signature.split(",")]
        signed_at = next((value for name, _, value in parts if name.strip() == "t"), "")
        if not signed_at.isdecimal():
            return None
        if abs(time.time() - int(signed_at)) > _WEBHOOK_TOLERANCE_SECONDS:
            return None
        expected = hmac.digest(
            self._settings.webhook_secret.get_secret_value().encode(),
            signed_at.encode() + b"." + body,
            hashlib.sha256,
        ).hex()
        given = [value for name, _, value in parts if name.strip() == "v1"]
        if not any(hmac.compare_digest(expected.encode(), value.encode()) for value in given):
            return None
        try:
            event = StripeEvent.model_validate_json(body)
        except ValidationError:
            return None
        return event if self.is_of_this_mode(livemode=event.livemode) else None

    def is_of_this_mode(self, *, livemode: bool) -> bool:
        return livemode == (self._settings.mode is StripeMode.LIVE)

    async def _request(
        self,
        method: str,
        path: str,
        fields: Mapping[str, str] | None = None,
        *,
        idempotency_key: str | None = None,
    ) -> httpx2.Response:
        """Tries again when the connection fails or Stripe is busy: every POST names its
        idempotency key, so none is done twice.
        """
        headers = {} if idempotency_key is None else {"Idempotency-Key": idempotency_key}
        status: int | None = None
        for _ in range(_MAX_ATTEMPTS):
            try:
                response = await self._http.request(method, path, data=fields, headers=headers)
            except httpx2.TransportError:
                status = None
                continue
            if response.is_success:
                return response
            status = response.status_code
            if status not in {409, 429} and status < HTTPStatus.INTERNAL_SERVER_ERROR:
                break
        # A 4xx is final but for a conflict, a rate limit and a key that is wrong or lacks a right.
        if status is not None and status in {400, 402, 404}:
            raise StripeRefusedError(status)
        raise StripeError(status)


@asynccontextmanager
async def open_stripe(
    settings: StripeSettings, transport: httpx2.AsyncBaseTransport | None = None
) -> AsyncGenerator[Stripe]:
    """`transport` stands in for Stripe in the tests."""
    async with httpx2.AsyncClient(
        base_url=str(settings.api_url).rstrip("/"),
        timeout=settings.timeout_seconds,
        transport=transport,
        headers={
            "Authorization": f"Bearer {settings.secret_key.get_secret_value()}",
            "Stripe-Version": _API_VERSION,
        },
    ) as http:
        yield Stripe(settings, http)


def _read[M: BaseModel](model: type[M], response: httpx2.Response) -> M:
    try:
        return model.model_validate_json(response.content)
    except ValidationError:
        # `from None`: pydantic's message quotes the answer.
        raise StripeError(response.status_code) from None
