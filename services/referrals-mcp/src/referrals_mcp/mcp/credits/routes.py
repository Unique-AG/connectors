"""The credits page, and the webhook Stripe reports payments to."""

import hmac
from http import HTTPStatus
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken
from fastmcp import FastMCP
import httpx2
from jinja2 import Environment
from jinja2 import FileSystemLoader
from starlette.requests import Request
from starlette.responses import HTMLResponse
from starlette.responses import RedirectResponse
from starlette.responses import Response

from referrals_mcp import contexts
from referrals_mcp.mcp.auth import StaticClientAuthProvider
from referrals_mcp.mcp.bodies import capped_body
from referrals_mcp.upstream import Stripe
from referrals_mcp.upstream import StripeMode

CREDITS_PATH = "/credits"
_WEBHOOK_PATH = "/stripe/webhook"
_COOKIE = "referrals_credits"
_SESSION_SECONDS = 30 * 60
_MAX_FORM_BYTES = 16 * 1024
_MAX_EVENT_BYTES = 512 * 1024
_TEMPLATES = Environment(loader=FileSystemLoader(Path(__file__).parent / "pages"), autoescape=True)
_WRONG_SIGN_IN = "The client ID or the client secret is not right."
_STRIPE_DOWN = "The payment service did not answer. Nothing was charged. Try again in a moment."


class CreditPages:
    """Lets a client see its credits and buy more, signed in with its id and secret, and lets a
    new one sign up.

    PROVISIONAL: the client id and secret stand in for a login until people register with an
    account of their own (see `Credits`). That replaces `_sign_in`, `_sign_up` and the cookie.

    The cookie holds the account's opaque key, sealed, for half an hour; nothing on the server
    remembers a session. `SameSite=Lax` keeps it off another site's form, and lets it come along
    when Stripe sends the browser back.
    """

    def __init__(
        self,
        *,
        auth: StaticClientAuthProvider,
        settings: contexts.CreditSettings,
        stripe_mode: StripeMode,
        stripe_url: str,
        base_url: str,
    ) -> None:
        assert settings.account_key is not None, "CreditSettings checks that it is set"
        self._auth: StaticClientAuthProvider = auth
        self._settings: contexts.CreditSettings = settings
        self._test_mode: bool = stripe_mode is StripeMode.TEST
        self._base_url: str = base_url
        self._cookies: Fernet = Fernet(
            contexts.AccountKeys(settings.account_key.get_secret_value()).session_key
        )
        # A browser holds a form's redirect to form-action too, and paying leads to Stripe.
        pay = "https://checkout.stripe.com"
        if httpx2.URL(stripe_url).host != "api.stripe.com":
            pay = stripe_url.rstrip("/")
        self._headers: dict[str, str] = {
            "Cache-Control": "no-store",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; "
                f"base-uri 'none'; form-action 'self' {pay}"
            ),
            # Not no-referrer: the browser would send `Origin: null`, which the guard refuses.
            "Referrer-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        }
        self._served: tuple[contexts.Credits, Stripe] | None = None

    def serve(self, charged: contexts.Credits, stripe: Stripe) -> None:
        """Called once the server's database is open, before it takes a request."""
        self._served = charged, stripe
        self._auth.self_registered = charged.self_registered_secret

    def mount(self, mcp: FastMCP) -> None:
        for path, method, endpoint in (
            (CREDITS_PATH, "GET", self._show),
            (f"{CREDITS_PATH}/sign-in", "POST", self._sign_in),
            (f"{CREDITS_PATH}/sign-up", "POST", self._sign_up),
            (f"{CREDITS_PATH}/sign-out", "POST", self._sign_out),
            (f"{CREDITS_PATH}/top-up", "POST", self._top_up),
            (f"{CREDITS_PATH}/return", "GET", self._return),
            (f"{CREDITS_PATH}/forget-card", "POST", self._forget_card),
            (_WEBHOOK_PATH, "POST", self._webhook),
        ):
            _ = mcp.custom_route(path, methods=[method])(endpoint)

    @property
    def _credits(self) -> contexts.Credits:
        assert self._served is not None, "the lifespan calls serve before the first request"
        return self._served[0]

    async def _show(self, request: Request) -> Response:
        account = self._account(request)
        return self._sign_in_page() if account is None else await self._account_page(account)

    async def _sign_in(self, request: Request) -> Response:
        form = await _form(request)
        client_id = form.get("client_id", "").strip()
        secret = form.get("client_secret", "").strip()
        client = await self._auth.get_client(client_id) if client_id else None
        if (
            client is None
            or client.client_secret is None
            or not hmac.compare_digest(client.client_secret.encode(), secret.encode())
        ):
            return self._sign_in_page(error=_WRONG_SIGN_IN, status_code=HTTPStatus.UNAUTHORIZED)
        return self._signed_in(await self._credits.open(client_id), self._to_page())

    async def _sign_up(self, _request: Request) -> Response:
        if not self._settings.self_registration:
            return self._sign_in_page(error="Sign-up is closed.", status_code=HTTPStatus.FORBIDDEN)
        client = await self._credits.sign_up()
        page = self._page("signed_up.html", client=client, mcp_url=f"{self._base_url}/mcp")
        return self._signed_in(await self._credits.open(client.client_id), page)

    async def _sign_out(self, _request: Request) -> Response:
        response = self._to_page()
        response.delete_cookie(_COOKIE, path=CREDITS_PATH)
        return response

    async def _top_up(self, request: Request) -> Response:
        account = self._account(request)
        if account is None:
            return self._to_page()
        form = await _form(request)
        pack = next(
            (pack for pack in self._settings.packs if str(pack.credits) == form.get("pack")), None
        )
        if pack is None:
            return await self._account_page(
                account, error="Choose how many credits to buy.", status_code=HTTPStatus.BAD_REQUEST
            )
        below = None
        if "recharge" in form:
            typed = form.get("below", "")
            below = int(typed) if typed.isascii() and typed.isdecimal() and len(typed) < 10 else 0
            # A higher one would still be above the balance after a top-up, and buy another.
            if not 1 <= below <= pack.credits:
                return await self._account_page(
                    account,
                    error=f"Top up automatically below 1 to {pack.credits:,} credits.",
                    status_code=HTTPStatus.BAD_REQUEST,
                )
        try:
            url = await self._credits.start_top_up(account, pack, recharge_below=below)
        except contexts.TopUpUnavailableError:
            return await self._account_page(
                account, error=_STRIPE_DOWN, status_code=HTTPStatus.BAD_GATEWAY
            )
        return RedirectResponse(url, HTTPStatus.SEE_OTHER, headers=self._headers)

    async def _return(self, request: Request) -> Response:
        """Where Stripe sends the browser after a payment, often before its webhook call."""
        account = self._account(request)
        if account is None:
            return self._to_page()
        try:
            paid = await self._credits.confirm(account, request.query_params.get("top_up", ""))
        except contexts.TopUpUnavailableError:
            paid = False
        if paid:
            return await self._account_page(account, notice="Payment received. Credits added.")
        return await self._account_page(
            account, notice="The payment is not confirmed yet. Reload this page in a moment."
        )

    async def _forget_card(self, request: Request) -> Response:
        account = self._account(request)
        if account is None:
            return self._to_page()
        try:
            await self._credits.forget_card(account)
        except contexts.TopUpUnavailableError:
            return await self._account_page(
                account,
                error="Automatic top-ups are off, but the payment service did not answer, so the "
                "card is still saved there. Remove it again in a moment.",
                status_code=HTTPStatus.BAD_GATEWAY,
            )
        return await self._account_page(
            account, notice="Automatic top-ups are off and the card is removed."
        )

    async def _webhook(self, request: Request) -> Response:
        assert self._served is not None, "the lifespan calls serve before the first request"
        charged, stripe = self._served
        body = await capped_body(request.receive, _MAX_EVENT_BYTES)
        if body is None:
            return Response(status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        event = stripe.read_event(body, request.headers.get("stripe-signature", ""))
        if event is None:
            return Response(status_code=HTTPStatus.BAD_REQUEST)
        try:
            await charged.take_event(event)
        except contexts.StripeEventError:
            return Response(status_code=HTTPStatus.BAD_REQUEST)
        return Response(status_code=HTTPStatus.NO_CONTENT)

    def _account(self, request: Request) -> str | None:
        """The key of the account the browser is signed in to."""
        try:
            sealed = request.cookies.get(_COOKIE, "")
            return self._cookies.decrypt(sealed, ttl=_SESSION_SECONDS).decode()
        except InvalidToken:
            return None

    def _signed_in(self, account: str, response: Response) -> Response:
        response.set_cookie(
            _COOKIE,
            self._cookies.encrypt(account.encode()).decode(),
            max_age=_SESSION_SECONDS,
            path=CREDITS_PATH,
            secure=self._base_url.startswith("https://"),
            httponly=True,
            samesite="lax",
        )
        return response

    def _to_page(self) -> Response:
        return RedirectResponse(CREDITS_PATH, HTTPStatus.SEE_OTHER, headers=self._headers)

    def _sign_in_page(
        self, *, error: str | None = None, status_code: int = HTTPStatus.OK
    ) -> Response:
        return self._page(
            "sign_in.html",
            error=error,
            sign_up=self._settings.self_registration,
            status_code=status_code,
        )

    async def _account_page(
        self,
        account: str,
        *,
        notice: str | None = None,
        error: str | None = None,
        status_code: int = HTTPStatus.OK,
    ) -> Response:
        status = await self._credits.status(account)
        if status is None:
            return self._sign_in_page()
        return self._page(
            "account.html",
            status=status,
            packs=self._settings.packs,
            costs=[(tool, cost) for tool, cost in self._settings.tool_costs.items() if cost],
            below=self._settings.recharge_below,
            max_recharges=self._settings.max_recharges_per_day,
            notice=notice,
            error=error,
            status_code=status_code,
        )

    def _page(
        self, template: str, *, status_code: int = HTTPStatus.OK, **values: object
    ) -> Response:
        html = _TEMPLATES.get_template(template).render(
            test_mode=self._test_mode, currency=self._settings.currency.upper(), **values
        )
        return HTMLResponse(html, status_code=status_code, headers=self._headers)


async def _form(request: Request) -> dict[str, str]:
    """The fields of a form post; none for a body longer than any form here."""
    body = await capped_body(request.receive, _MAX_FORM_BYTES)
    return {} if body is None else dict(httpx2.QueryParams(body.decode("latin-1")).multi_items())
