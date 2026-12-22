"""A stand-in for Stripe's test mode on this machine, to try the credits page without a Stripe
account: the payment page, the saved card, the automatic charge and the signed webhook calls.

    uv run poe fake-stripe        # then serve the MCP with STRIPE_API_URL=http://127.0.0.1:12111

It takes Stripe's own test cards, and no other: 4242 4242 4242 4242 pays, 4000 0000 0000 0002 is
declined, 4000 0000 0000 0341 pays once and is declined when charged again, and
4000 0025 0000 3155 pays once and then asks for the bank's approval, which nobody is there to give.

It checks what a request must hold, answers in Stripe's shapes and forgets everything when it
stops. It is not Stripe: before going live, try Stripe's own test mode with an sk_test_ key.
"""

import argparse
import asyncio
import hashlib
import hmac
import json
import secrets
import time
from typing import cast

import httpx2
from jinja2 import Environment
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse
from starlette.responses import JSONResponse
from starlette.responses import RedirectResponse
from starlette.responses import Response
from starlette.routing import Route
import uvicorn

_PAYS = "4242424242424242"
_DECLINED = "4000000000000002"
_DECLINED_LATER = "4000000000000341"
_ASKS_LATER = "4000002500003155"
_CARDS = {_PAYS, _DECLINED, _DECLINED_LATER, _ASKS_LATER}
_PAGE = Environment(autoescape=True).from_string("""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Fake Stripe Checkout</title>
<style>body{font:16px/1.5 system-ui;max-width:26rem;margin:3rem auto;padding:0 1rem}
input,button{font:inherit;padding:.6rem;width:100%;box-sizing:border-box;margin:.4rem 0}
.error{color:#b3261e}</style>
<h1>Fake Stripe Checkout</h1><p>{{ product }}: <b>{{ currency }} {{ price }}</b></p>
{% if saves %}<p>This card is saved for later payments.</p>{% endif %}
{% if error %}<p class="error" role="alert">{{ error }}</p>{% endif %}
<form method="post"><label>Card number<input name="card" value="4242 4242 4242 4242"></label>
<button>Pay</button></form><p><a href="{{ cancel_url }}">Back</a></p></html>""")


class FakeStripe:
    """`webhook_url` is told of each payment, unless `webhooks` is off, as when Stripe's call is
    late or lost. `outage` answers every API request with a 503. `charges` counts the payments
    that went through, by the id of the top-up each was for.
    """

    def __init__(
        self,
        *,
        base_url: str,
        secret_key: str,
        webhook_secret: str,
        webhook_url: str,
        webhook_transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.webhooks: bool = True
        self.outage: bool = False
        self.charges: list[str] = []
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.customers: dict[str, str] = {}
        self._base_url: str = base_url
        self._secret_key: str = secret_key
        self._webhook_secret: str = webhook_secret
        self._webhook_url: str = webhook_url
        self._webhook_transport: httpx2.AsyncBaseTransport | None = webhook_transport
        self._sessions: dict[str, dict[str, str]] = {}
        self._intents: dict[str, dict[str, object]] = {}
        # Each saved card's number, by payment method.
        self._cards: dict[str, str] = {}
        # The first answer to each idempotency key, with the form it was for.
        self._answers: dict[str, tuple[dict[str, str], Response]] = {}
        self._in_progress: set[str] = set()

    def app(self) -> Starlette:
        return Starlette(
            routes=[
                Route("/v1/checkout/sessions", self._open_session, methods=["POST"]),
                Route("/v1/checkout/sessions/{id}", self._read_session, methods=["GET"]),
                Route("/v1/payment_intents", self._charge, methods=["POST"]),
                Route("/v1/customers/{id}", self._delete_customer, methods=["DELETE"]),
                Route("/pay/{id}", self._pay, methods=["GET", "POST"]),
            ]
        )

    def sign(self, body: bytes, *, at: int | None = None) -> str:
        signed_at = int(time.time()) if at is None else at
        digest = hmac.digest(
            self._webhook_secret.encode(), b"%d." % signed_at + body, hashlib.sha256
        )
        return f"t={signed_at},v1={digest.hex()}"

    def event(self, kind: str, data: dict[str, object], *, livemode: bool = False) -> bytes:
        event = {
            "id": f"evt_{secrets.token_hex(8)}",
            "object": "event",
            "type": kind,
            "livemode": livemode,
            "data": {"object": data},
        }
        return json.dumps(event).encode()

    def intent_of(self, top_up_id: str) -> dict[str, object]:
        return next(
            intent
            for intent in self._intents.values()
            if intent["metadata"] == {"top_up_id": top_up_id}
        )

    async def _open_session(self, request: Request) -> Response:
        form = await _form(request)
        if (refused := self._refused(request, form)) is not None:
            return refused
        if form.get("mode") != "payment" or not form.get("success_url"):
            return _error(400, "invalid_request_error", "parameter_missing")
        session_id = f"cs_test_{secrets.token_hex(12)}"
        self._sessions[session_id] = {**form, "status": "open"}
        return self._answer(request, form, JSONResponse(self._session(session_id)))

    async def _read_session(self, request: Request) -> Response:
        if (refused := self._refused(request, {})) is not None:
            return refused
        session_id = cast(str, request.path_params["id"])
        if session_id not in self._sessions:
            return _error(404, "invalid_request_error", "resource_missing")
        expand = request.query_params.get("expand[]") == "payment_intent"
        return JSONResponse(self._session(session_id, expand=expand))

    def _session(self, session_id: str, *, expand: bool = False) -> dict[str, object]:
        session = self._sessions[session_id]
        intent: object = session.get("intent")
        if expand and isinstance(intent, str):
            intent = self._intents[intent]
        return {
            "id": session_id,
            "object": "checkout.session",
            "status": session["status"],
            "url": f"{self._base_url}/pay/{session_id}" if session["status"] == "open" else None,
            "metadata": {"top_up_id": session["metadata[top_up_id]"]},
            "payment_intent": intent,
        }

    async def _pay(self, request: Request) -> Response:
        session_id = cast(str, request.path_params["id"])
        session = self._sessions[session_id]
        price_data = "line_items[0][price_data]"
        saves = session.get("payment_intent_data[setup_future_usage]") == "off_session"
        error = None
        if request.method == "POST":
            card = (await _form(request)).get("card", "").replace(" ", "")
            if session["status"] != "open":
                error = "This payment is already done."
            elif card not in _CARDS:
                error = "Only Stripe's test cards work here."
            elif card == _DECLINED:
                error = "Your card was declined."
            else:
                customer = payment_method = None
                if saves:
                    customer = f"cus_{secrets.token_hex(7)}"
                    payment_method = f"pm_{secrets.token_hex(12)}"
                    self.customers[customer] = payment_method
                    self._cards[payment_method] = card
                intent = self._intent(
                    amount=int(session[f"{price_data}[unit_amount]"]),
                    currency=session[f"{price_data}[currency]"],
                    top_up_id=session["payment_intent_data[metadata][top_up_id]"],
                    customer=customer,
                    payment_method=payment_method,
                )
                session |= {"status": "complete", "intent": str(intent["id"])}
                await self.report("payment_intent.succeeded", intent)
                await self.report("checkout.session.completed", self._session(session_id))
                return RedirectResponse(session["success_url"], 303)
        return HTMLResponse(
            _PAGE.render(
                product=session[f"{price_data}[product_data][name]"],
                currency=session[f"{price_data}[currency]"].upper(),
                price=f"{int(session[f'{price_data}[unit_amount]']) / 100:.2f}",
                saves=saves,
                error=error,
                cancel_url=session["cancel_url"],
            )
        )

    async def _charge(self, request: Request) -> Response:
        form = await _form(request)
        if (refused := self._refused(request, form)) is not None:
            return refused
        customer, payment_method = form.get("customer", ""), form.get("payment_method", "")
        if self.customers.get(customer) != payment_method:
            return self._answer(
                request, form, _error(400, "invalid_request_error", "resource_missing")
            )
        assert (form["off_session"], form["confirm"]) == ("true", "true"), "nobody is there to pay"
        # Another request with the same key is refused meanwhile, as Stripe does.
        key = request.headers["idempotency-key"]
        self._in_progress.add(key)
        await asyncio.sleep(0.02)
        self._in_progress.remove(key)
        card = self._cards[payment_method]
        if card in {_DECLINED_LATER, _ASKS_LATER}:
            code = "card_declined" if card == _DECLINED_LATER else "authentication_required"
            return self._answer(request, form, _error(402, "card_error", code))
        intent = self._intent(
            amount=int(form["amount"]),
            currency=form["currency"],
            top_up_id=form["metadata[top_up_id]"],
            customer=customer,
            payment_method=payment_method,
        )
        response = self._answer(request, form, JSONResponse(intent))
        await self.report("payment_intent.succeeded", intent)
        return response

    async def _delete_customer(self, request: Request) -> Response:
        if (refused := self._refused(request, {})) is not None:
            return refused
        customer = cast(str, request.path_params["id"])
        if self.customers.pop(customer, None) is None:
            return _error(404, "invalid_request_error", "resource_missing")
        return JSONResponse({"id": customer, "object": "customer", "deleted": True})

    def _intent(
        self,
        *,
        amount: int,
        currency: str,
        top_up_id: str,
        customer: str | None,
        payment_method: str | None,
    ) -> dict[str, object]:
        intent_id = f"pi_{secrets.token_hex(12)}"
        self.charges.append(top_up_id)
        self._intents[intent_id] = {
            "id": intent_id,
            "object": "payment_intent",
            "status": "succeeded",
            "amount": amount,
            "currency": currency,
            "livemode": False,
            "customer": customer,
            "payment_method": payment_method,
            "metadata": {"top_up_id": top_up_id},
        }
        return self._intents[intent_id]

    async def report(self, kind: str, data: dict[str, object]) -> None:
        if not self.webhooks:
            return
        body = self.event(kind, data)
        async with httpx2.AsyncClient(transport=self._webhook_transport) as http:
            try:
                _ = await http.post(
                    self._webhook_url,
                    content=body,
                    headers={
                        "Stripe-Signature": self.sign(body),
                        "Content-Type": "application/json",
                    },
                )
            except httpx2.TransportError:
                # Stripe tries again for days; the MCP is only not up yet.
                return

    def _refused(self, request: Request, form: dict[str, str]) -> Response | None:
        """The answer to a request that is not carried out: an outage, a wrong key, or one that
        was answered before under the same idempotency key.
        """
        self.requests.append((f"{request.method} {request.url.path}", form))
        if self.outage:
            return _error(503, "api_error", "unavailable")
        if request.headers.get("authorization") != f"Bearer {self._secret_key}":
            return _error(401, "invalid_request_error", "api_key_invalid")
        key = request.headers.get("idempotency-key")
        if key in self._in_progress:
            return _error(409, "idempotency_error", "idempotency_key_in_use")
        if key is None or key not in self._answers:
            return None
        asked, answer = self._answers[key]
        return answer if asked == form else _error(400, "idempotency_error", "key_reused")

    def _answer(self, request: Request, form: dict[str, str], answer: Response) -> Response:
        key = request.headers.get("idempotency-key")
        if key is not None:
            self._answers[key] = (form, answer)
        return answer


def _error(status: int, kind: str, code: str) -> Response:
    return JSONResponse({"error": {"type": kind, "code": code}}, status)


async def _form(request: Request) -> dict[str, str]:
    return dict(httpx2.QueryParams((await request.body()).decode()).multi_items())


class _Args(argparse.Namespace):
    port: int = 12111
    secret_key: str = "sk_test_fake"
    webhook_secret: str = "whsec_fake"
    webhook_url: str = "http://127.0.0.1:8000/stripe/webhook"


def main() -> None:
    assert __doc__ is not None
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    _ = parser.add_argument("--port", type=int)
    _ = parser.add_argument("--secret-key", help="STRIPE_SECRET_KEY")
    _ = parser.add_argument("--webhook-secret", help="STRIPE_WEBHOOK_SECRET")
    _ = parser.add_argument("--webhook-url")
    args = parser.parse_args(namespace=_Args())
    fake = FakeStripe(
        base_url=f"http://127.0.0.1:{args.port}",
        secret_key=args.secret_key,
        webhook_secret=args.webhook_secret,
        webhook_url=args.webhook_url,
    )
    uvicorn.run(fake.app(), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
