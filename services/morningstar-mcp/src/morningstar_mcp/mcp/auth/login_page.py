# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

"""The page a user signs in on, and the cookie that proves the form came from it."""

import hashlib
import hmac
from pathlib import Path
import secrets

from jinja2 import Environment
from jinja2 import FileSystemLoader
from starlette.requests import Request
from starlette.responses import HTMLResponse
from starlette.responses import RedirectResponse

_PAGES = Environment(loader=FileSystemLoader(Path(__file__).parent / "pages"), autoescape=True)
_CSRF_COOKIE_PREFIX = "mcp_sign_in_"
# The page holds a password field: no cache, no referrer off-site, no frame, no script.
# no-referrer would also make the browser send `Origin: null` on the form POST, which the
# origin guard refuses. No form-action either: a browser applies it to the redirect the POST
# answers with, which goes to the client's callback.
_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    ),
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}
# The redirect carries the authorization code: no cache, and no referrer to the callback.
_CALLBACK_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def login_page(
    *,
    title: str,
    request_id: str,
    csrf_token: str,
    note: str,
    client_name: str,
    callback: str,
    username: str = "",
    error: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    """`client_name` is what the client registered itself as, so anyone can claim any name;
    `callback` is where the code goes, which the allowlist vouches for.
    """
    html = _PAGES.get_template("login.html").render(
        title=title,
        request_id=request_id,
        csrf_token=csrf_token,
        note=note,
        client_name=client_name,
        callback=callback,
        username=username,
        error=error,
    )
    return HTMLResponse(html, status_code=status_code, headers=_HEADERS)


def callback_redirect(location: str) -> RedirectResponse:
    return RedirectResponse(location, status_code=302, headers=_CALLBACK_HEADERS)


def message_page(*, title: str, message: str, status_code: int) -> HTMLResponse:
    html = _PAGES.get_template("message.html").render(title=title, message=message)
    return HTMLResponse(html, status_code=status_code, headers=_HEADERS)


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_cookie(request_id: str) -> str:
    """One cookie per sign-in, so two open at once do not replace each other's."""
    return _CSRF_COOKIE_PREFIX + hashlib.sha256(request_id.encode()).hexdigest()[:16]


def csrf_token_matches(request: Request, request_id: str, submitted: str) -> bool:
    """The double-submit check: the form's token is the one in the cookie the page set. Compared
    as bytes, since `compare_digest` refuses a string that is not ASCII.
    """
    expected = request.cookies.get(csrf_cookie(request_id))
    return expected is not None and hmac.compare_digest(expected.encode(), submitted.encode())
