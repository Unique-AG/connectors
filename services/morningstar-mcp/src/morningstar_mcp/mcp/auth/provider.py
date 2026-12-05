# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

from collections.abc import Callable
import hashlib
import logging
import secrets
import time
from typing import NoReturn, override
import uuid

from fastmcp.server.auth import AccessToken
from fastmcp.server.auth import OAuthProvider
import httpx2
from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import AuthorizationCode
from mcp.server.auth.provider import AuthorizationParams
from mcp.server.auth.provider import AuthorizeError
from mcp.server.auth.provider import construct_redirect_uri
from mcp.server.auth.provider import RefreshToken
from mcp.server.auth.provider import RegistrationError
from mcp.server.auth.provider import TokenError
from mcp.server.auth.routes import cors_middleware
from mcp.server.auth.routes import REVOCATION_PATH
from mcp.server.auth.settings import ClientRegistrationOptions
from mcp.server.auth.settings import RevocationOptions
from mcp.server.transport_security import RequestBodyLimitMiddleware
from mcp.shared.auth import OAuthClientInformationFull
from mcp.shared.auth import OAuthToken
from pydantic import AnyUrl
from pydantic import BaseModel
from pydantic import SecretStr
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import request_response
from starlette.routing import Route
from starlette.types import ASGIApp
from starlette.types import Message

from morningstar_mcp.mcp.auth.login_page import callback_redirect
from morningstar_mcp.mcp.auth.login_page import csrf_cookie
from morningstar_mcp.mcp.auth.login_page import csrf_token_matches
from morningstar_mcp.mcp.auth.login_page import login_page
from morningstar_mcp.mcp.auth.login_page import message_page
from morningstar_mcp.mcp.auth.login_page import new_csrf_token
from morningstar_mcp.mcp.auth.redirects import callback_label
from morningstar_mcp.mcp.auth.redirects import RedirectUriPolicy
from morningstar_mcp.mcp.auth.settings import AuthSettings
from morningstar_mcp.mcp.auth.tokens import TOKEN_MARGIN_SECONDS
from morningstar_mcp.mcp.auth.tokens import UpstreamTokens
from morningstar_mcp.shared import AuthStore
from morningstar_mcp.shared import IssuedToken
from morningstar_mcp.shared import PendingSignIn
from morningstar_mcp.shared import UpstreamCredentials
from morningstar_mcp.shared import UserSignIn
from morningstar_mcp.upstream import Upstream
from morningstar_mcp.upstream import UpstreamError
from morningstar_mcp.upstream import UpstreamUnavailableError

LOGIN_PATH = "/sign-in"
_TITLE = "Unique Morningstar MCP"
_AUTHORIZATION_CODE_SECONDS = 5 * 60
_PENDING_SIGN_IN_SECONDS = 10 * 60
# A client that registered but never got a token is deleted after this long.
_UNUSED_CLIENT_SECONDS = 60 * 60
_MAX_USERNAME_LENGTH = 320
_MAX_PASSWORD_LENGTH = 1024
# What one unauthenticated request may make the server keep.
_MAX_REDIRECT_URIS = 10
_MAX_REGISTRATION_BYTES = 16 * 1024
_MAX_STATE_LENGTH = 2048
_MAX_SCOPE_LENGTH = 1024
_MAX_RESOURCE_LENGTH = 2048
# An S256 challenge is 43 characters; RFC 7636 caps a verifier, and so a plain one, at 128.
_MAX_CODE_CHALLENGE_LENGTH = 128
# The sign-in and revocation forms hold a few short fields.
_MAX_FORM_BYTES = 16 * 1024
_MAX_CLIENT_NAME_SHOWN = 100
# Postgres cannot keep or look up a string that holds one.
_NUL = "\x00"
_EXPIRED = "This sign-in link has expired or was already used. Start again from your MCP client."
_UNCHECKED = "The sign-in could not be checked. Try again."
_NO_MCP_ACCESS = (
    "Morningstar accepted your sign-in, but this account has no access to its MCP server. Ask "
    "your Morningstar account rep to turn it on."
)
_KEEPS_PASSWORD = "Your password is kept encrypted, so you stay signed in."
_KEEPS_TOKEN = (
    "Your password is not kept. Morningstar's sign-in lasts an hour, then you sign in again."
)
_LOGGER = logging.getLogger(__name__)


class CredentialsAuthProvider(OAuthProvider):
    """An OAuth server for the MCP's clients, where each user signs in on `LOGIN_PATH` with their
    Morningstar username and password. Morningstar swaps them for a token, and the store keeps
    the token, and the password too with `store_password`, for the calls made for that user.
    Each access token names the user as its subject, which FastMCP keeps for the request:
    `get_access_token().subject`.

    Without `store_password` nothing can fetch the next Morningstar token, so the access token
    ends just before the one it carries, with no refresh token: the client's next call is
    refused, and it sends the user back here.
    """

    def __init__(
        self,
        *,
        base_url: str,
        settings: AuthSettings,
        store: Callable[[], AuthStore],
        upstream: Callable[[], Upstream],
        tokens: UpstreamTokens,
    ) -> None:
        super().__init__(
            base_url=base_url,
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=True),
        )
        self._settings: AuthSettings = settings
        self._redirect_policy: RedirectUriPolicy = RedirectUriPolicy(
            allowed_hosts=settings.allowed_redirect_hosts,
            allowed_schemes=settings.allowed_redirect_schemes,
        )
        self._store: Callable[[], AuthStore] = store
        self._upstream: Callable[[], Upstream] = upstream
        self._tokens: UpstreamTokens = tokens
        self._login_url: str = f"{base_url.rstrip('/')}{LOGIN_PATH}"
        self._secure_cookies: bool = base_url.startswith("https://")

    @override
    def get_routes(self, mcp_path: str | None = None) -> list[Route]:
        routes = [
            Route(
                REVOCATION_PATH,
                endpoint=_form_sized(cors_middleware(self._revoke, ["POST", "OPTIONS"])),
                methods=["POST", "OPTIONS"],
            )
            if route.path == REVOCATION_PATH
            else route
            for route in super().get_routes(mcp_path)
        ]
        return [
            *routes,
            Route(LOGIN_PATH, self._show_sign_in, methods=["GET"]),
            Route(LOGIN_PATH, _form_sized(request_response(self._sign_in)), methods=["POST"]),
        ]

    @override
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        """The client with only the redirect URIs the allowlist still takes, or None when it
        takes none: a host taken off it no longer receives codes, even for a client that
        registered before.
        """
        if _NUL in client_id:
            return None
        client = await self._store().get_client(client_id)
        if client is None:
            return None
        registered = OAuthClientInformationFull.model_validate_json(client.registration)
        allowed = [
            uri
            for uri in registered.redirect_uris or []
            if self._redirect_policy.rejection_reason(str(uri)) is None
        ]
        if not allowed:
            return None
        return registered.model_copy(update={"redirect_uris": allowed})

    @override
    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        """Registration is open, so the redirect URI is all that ties a code to a real client:
        without the allowlist, anyone could send a user to this sign-in page and receive their
        code at a callback of their own.
        """
        assert client_info.client_id is not None, "the SDK assigns the id before registering"
        uris = client_info.redirect_uris or []
        if not 1 <= len(uris) <= _MAX_REDIRECT_URIS:
            raise RegistrationError(
                error="invalid_redirect_uri",
                error_description=f"Register between 1 and {_MAX_REDIRECT_URIS} redirect URIs",
            )
        for uri in uris:
            reason = self._redirect_policy.rejection_reason(str(uri))
            if reason is not None:
                raise RegistrationError(
                    error="invalid_redirect_uri",
                    error_description=f"Redirect URI {uri} {reason}",
                )
        # A confidential client's secret is kept as it came: the SDK compares it as sent, and it
        # refreshes nothing without a refresh token, which only a hash of is kept.
        registration = client_info.model_dump_json()
        if len(registration) > _MAX_REGISTRATION_BYTES:
            raise RegistrationError(
                error="invalid_client_metadata",
                error_description=f"The client metadata is over {_MAX_REGISTRATION_BYTES} bytes",
            )
        await self._store().save_client(
            client_id=client_info.client_id, registration=registration, now=time.time()
        )

    @override
    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        assert client.client_id is not None, "a registered client has an id"
        scopes = " ".join(params.scopes or [])
        for name, value, limit in [
            ("state", params.state, _MAX_STATE_LENGTH),
            ("scope", scopes, _MAX_SCOPE_LENGTH),
            ("resource", params.resource, _MAX_RESOURCE_LENGTH),
            ("code_challenge", params.code_challenge, _MAX_CODE_CHALLENGE_LENGTH),
        ]:
            if value is None:
                continue
            if len(value) > limit:
                raise AuthorizeError(
                    error="invalid_request",
                    error_description=f"The {name} is longer than {limit} characters",
                )
            if _NUL in value:
                raise AuthorizeError(
                    error="invalid_request", error_description=f"The {name} holds a NUL character"
                )
        now = time.time()
        request_id = secrets.token_urlsafe(32)
        await self._store().save_pending_sign_in(
            PendingSignIn(
                request_id=request_id,
                client_id=client.client_id,
                scopes=scopes,
                code_challenge=params.code_challenge,
                redirect_uri=str(params.redirect_uri),
                redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
                state=params.state,
                resource=params.resource,
                expires_at=now + _PENDING_SIGN_IN_SECONDS,
            )
        )
        return f"{self._login_url}?request_id={request_id}"

    @override
    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        assert client.client_id is not None, "a registered client has an id"
        if _NUL in authorization_code:
            return None
        code = await self._store().get_authorization_code(
            authorization_code, client_id=client.client_id, now=time.time()
        )
        if code is None:
            return None
        return AuthorizationCode(
            code=code.code,
            scopes=code.scopes.split(),
            expires_at=code.expires_at,
            client_id=code.client_id,
            code_challenge=code.code_challenge,
            redirect_uri=AnyUrl(code.redirect_uri),
            redirect_uri_provided_explicitly=code.redirect_uri_provided_explicitly,
            resource=code.resource,
            subject=code.subject,
        )

    @override
    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        """A code used twice was stolen or replayed, so the tokens its first use issued are
        revoked too.
        """
        assert client.client_id is not None, "a registered client has an id"
        assert authorization_code.subject is not None, "every code this provider issues has one"
        store = self._store()
        pair = await self._next_pair(
            store,
            family_id=str(uuid.uuid4()),
            client_id=client.client_id,
            scopes=authorization_code.scopes,
            resource=authorization_code.resource,
            subject=authorization_code.subject,
        )
        if not await store.exchange_authorization_code(
            authorization_code.code,
            pair.token,
            access_hash=pair.access_hash,
            refresh_hash=pair.refresh_hash,
            now=pair.issued_at,
        ):
            raise TokenError(
                error="invalid_grant", error_description="Authorization code was already used"
            )
        return pair.response

    @override
    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        # Without kept passwords none is issued, so one from before they were turned off is refused.
        if not self._settings.store_password:
            return None
        token = await self._store().get_token_by_refresh_hash(_hash(refresh_token))
        if token is None or token.client_id != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=token.client_id,
            scopes=token.scopes.split(),
            expires_at=int(token.refresh_token_expires_at),
            subject=token.subject,
        )

    @override
    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        """Replaces the pair with the next one. A refresh token used twice was stolen or
        replayed, so its whole family is revoked and the user signs in again.
        """
        store = self._store()
        now = time.time()
        token = await store.get_token_by_refresh_hash(_hash(refresh_token.token))
        if token is None or token.refresh_token_expires_at < now:
            raise TokenError(error="invalid_grant", error_description="Refresh token has expired")
        if token.revoked_at is not None:
            await self._revoke_reused(store, token.family_id, now=now)
        granted = token.scopes.split()
        if not set(scopes) <= set(granted):
            raise TokenError(
                error="invalid_scope",
                error_description="The requested scopes exceed those granted",
            )
        pair = await self._next_pair(
            store,
            family_id=token.family_id,
            client_id=token.client_id,
            scopes=scopes or granted,
            resource=token.resource,
            subject=token.subject,
        )
        # Fetching the next Morningstar token can take long enough for the refresh token to end.
        if token.refresh_token_expires_at < pair.issued_at:
            raise TokenError(error="invalid_grant", error_description="Refresh token has expired")
        if not await store.rotate_tokens(
            token.id,
            pair.token,
            access_hash=pair.access_hash,
            refresh_hash=pair.refresh_hash,
            now=pair.issued_at,
        ):
            await self._revoke_reused(store, token.family_id, now=pair.issued_at)
        return pair.response

    @override
    async def load_access_token(self, token: str) -> AccessToken | None:
        record = await self._store().get_token_by_access_hash(_hash(token))
        if (
            record is None
            or record.revoked_at is not None
            or record.access_token_expires_at < time.time()
        ):
            return None
        return AccessToken(
            token=token,
            client_id=record.client_id,
            scopes=record.scopes.split(),
            expires_at=int(record.access_token_expires_at),
            resource=record.resource,
            subject=record.subject,
            claims={"sub": record.subject},
        )

    @override
    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        store = self._store()
        record = await store.get_token_by_access_hash(
            _hash(token.token)
        ) or await store.get_token_by_refresh_hash(_hash(token.token))
        if record is not None:
            await store.revoke_family(record.family_id, now=time.time())

    async def purge(self) -> None:
        """Deletes what can no longer be used, and signs out each user whose sign-in another
        encryption key sealed, or that holds a password the settings no longer keep.
        """
        now = time.time()
        await self._store().purge_expired(
            now=now,
            failed_sign_ins_before=now - self._failed_sign_in_window_seconds,
            sign_ins_before=now - _AUTHORIZATION_CODE_SECONDS,
            unused_clients_before=now - _UNUSED_CLIENT_SECONDS,
            idle_clients_before=now - self._settings.refresh_token_days * 86400,
            keep_passwords=self._settings.store_password,
        )

    async def _revoke(self, request: Request) -> Response:
        """The SDK's revocation, for public clients too: its request model requires a
        `client_secret`, which a client registered with `token_endpoint_auth_method: none`
        never sends.
        """
        form = await request.form(max_files=0, max_fields=8)
        params = httpx2.QueryParams()
        for key, value in form.multi_items():
            if isinstance(value, str):
                params = params.add(key, value)
        if "client_secret" not in params:
            params = params.set("client_secret", "")
        body = str(params).encode()

        async def receive() -> Message:
            return {"type": "http.request", "body": body, "more_body": False}

        handler = RevocationHandler(self, ClientAuthenticator(self))
        return await handler.handle(Request(request.scope, receive))

    async def _show_sign_in(self, request: Request) -> Response:
        pending = await self._pending_sign_in(request.query_params.get("request_id", ""))
        if pending is None:
            return message_page(title=_TITLE, message=_EXPIRED, status_code=400)
        return await self._form(pending)

    async def _sign_in(self, request: Request) -> Response:
        form = await request.form(max_files=0, max_fields=4)
        request_id = _field(form.get("request_id"))
        username = _field(form.get("username")).strip()
        password = _field(form.get("password"))
        store = self._store()
        pending = await self._pending_sign_in(request_id)
        if pending is None:
            return message_page(title=_TITLE, message=_EXPIRED, status_code=400)
        if not csrf_token_matches(request, request_id, _field(form.get("csrf_token"))):
            return await self._form(
                pending, username=username, error="Your session expired. Sign in again.", status=400
            )
        if refusal := _form_refusal(username, password):
            return await self._form(pending, username=username, error=refusal, status=400)
        now = time.time()
        attempt = await store.reserve_sign_in_attempt(
            username,
            now=now,
            since=now - self._failed_sign_in_window_seconds,
            limit=self._settings.max_failed_sign_ins,
        )
        if attempt is None:
            return await self._form(
                pending,
                username=username,
                error="Too many failed sign-ins. Try again later.",
                status=429,
            )
        credentials = UpstreamCredentials(username=username, password=SecretStr(password))
        upstream = self._upstream()
        try:
            token = await upstream.fetch_token(credentials)
        except UpstreamError as error:
            _LOGGER.warning("Morningstar could not check a sign-in", exc_info=True)
            # Only an answer that never came says nothing about the password; any other counts.
            if isinstance(error, UpstreamUnavailableError):
                await store.discard_sign_in_attempt(attempt)
            return await self._form(pending, username=username, error=_UNCHECKED, status=503)
        if token is None:
            return await self._form(
                pending, username=username, error="Wrong username or password.", status=401
            )
        await store.clear_failed_sign_ins(username)
        try:
            has_access = await upstream.has_mcp_access(token)
        except UpstreamError:
            _LOGGER.warning("Morningstar could not check MCP access", exc_info=True)
            return await self._form(pending, username=username, error=_UNCHECKED, status=503)
        if not has_access:
            return await self._form(pending, username=username, error=_NO_MCP_ACCESS, status=403)
        # Read again: Morningstar may have taken long enough to end the pending sign-in.
        now = time.time()
        subject = await store.save_sign_in(
            UserSignIn(
                username=username,
                password=credentials.password if self._settings.store_password else None,
                token=token,
            ),
            now=now,
        )
        code = secrets.token_urlsafe(32)
        completed = await store.complete_sign_in(
            request_id,
            code=code,
            subject=subject,
            code_expires_at=now + _AUTHORIZATION_CODE_SECONDS,
            now=now,
        )
        if completed is None:
            return message_page(title=_TITLE, message=_EXPIRED, status_code=400)
        response = callback_redirect(
            construct_redirect_uri(completed.redirect_uri, code=code, state=completed.state)
        )
        response.delete_cookie(csrf_cookie(request_id), path=LOGIN_PATH)
        return response

    async def _pending_sign_in(self, request_id: str) -> PendingSignIn | None:
        """None once it expired, or its callback is no longer on the allowlist."""
        if _NUL in request_id:
            return None
        pending = await self._store().get_pending_sign_in(request_id, now=time.time())
        if (
            pending is None
            or self._redirect_policy.rejection_reason(pending.redirect_uri) is not None
        ):
            return None
        return pending

    async def _form(
        self,
        pending: PendingSignIn,
        *,
        username: str = "",
        error: str | None = None,
        status: int = 200,
    ) -> Response:
        """A new CSRF token with every form, set in the cookie the submission is checked with."""
        client = await self.get_client(pending.client_id)
        client_name = _shown_name(client.client_name if client is not None else None)
        token = new_csrf_token()
        response = login_page(
            title=_TITLE,
            request_id=pending.request_id,
            csrf_token=token,
            note=_KEEPS_PASSWORD if self._settings.store_password else _KEEPS_TOKEN,
            client_name=client_name,
            callback=callback_label(pending.redirect_uri),
            username=username,
            error=error,
            status_code=status,
        )
        response.set_cookie(
            csrf_cookie(pending.request_id),
            token,
            max_age=_PENDING_SIGN_IN_SECONDS,
            path=LOGIN_PATH,
            secure=self._secure_cookies,
            httponly=True,
            samesite="lax",
        )
        return response

    async def _next_pair(
        self,
        store: AuthStore,
        *,
        family_id: str,
        client_id: str,
        scopes: list[str],
        resource: str | None,
        subject: str,
    ) -> _NewPair:
        """The family's next pair, once the user's Morningstar token is known to work."""
        sign_in = await self._current_sign_in(store, subject)
        if sign_in is None:
            await self._tokens.sign_out(subject)
            raise TokenError(error="invalid_grant", error_description="Sign in again")
        access_token = secrets.token_urlsafe(32)
        refresh_token = secrets.token_urlsafe(32)
        now = time.time()
        if self._settings.store_password:
            access_expires_at = now + self._settings.access_token_minutes * 60
            refresh_expires_at = now + self._settings.refresh_token_days * 86400
        else:
            # The refresh token is never handed out, so it ends with the access token.
            access_expires_at = sign_in.token.expires_at - TOKEN_MARGIN_SECONDS
            refresh_expires_at = access_expires_at
        return _NewPair(
            token=IssuedToken(
                id=str(uuid.uuid4()),
                family_id=family_id,
                client_id=client_id,
                scopes=" ".join(scopes),
                resource=resource,
                subject=subject,
                access_token_expires_at=access_expires_at,
                refresh_token_expires_at=refresh_expires_at,
            ),
            response=OAuthToken(
                access_token=access_token,
                token_type="Bearer",
                expires_in=max(int(access_expires_at - now), 0),
                scope=" ".join(scopes) or None,
                refresh_token=refresh_token if self._settings.store_password else None,
            ),
            access_hash=_hash(access_token),
            refresh_hash=_hash(refresh_token),
            issued_at=now,
        )

    async def _current_sign_in(self, store: AuthStore, subject: str) -> UserSignIn | None:
        try:
            return await self._tokens.current(subject)
        except UpstreamError:
            # Morningstar could not say whether it still takes the password; the next call asks.
            _LOGGER.warning("Morningstar could not renew a sign-in", exc_info=True)
            return await store.get_sign_in(subject)

    @staticmethod
    async def _revoke_reused(store: AuthStore, family_id: str, *, now: float) -> NoReturn:
        await store.revoke_family(family_id, now=now)
        raise TokenError(error="invalid_grant", error_description="Refresh token was already used")

    @property
    def _failed_sign_in_window_seconds(self) -> float:
        return self._settings.failed_sign_in_window_minutes * 60


class _NewPair(BaseModel):
    """A family's next pair before it is saved: what the client gets, and what the store keeps."""

    token: IssuedToken
    response: OAuthToken
    access_hash: str
    refresh_hash: str
    issued_at: float


def _form_sized(app: ASGIApp) -> ASGIApp:
    return RequestBodyLimitMiddleware(app, _MAX_FORM_BYTES)


def _shown_name(client_name: str | None) -> str:
    """What the client calls itself, on one line and in reading order: a control or format
    character, such as one that reverses the text after it, would let the name rewrite the
    sentence it stands in.
    """
    printable = "".join(char if char.isprintable() else " " for char in client_name or "")
    return " ".join(printable.split())[:_MAX_CLIENT_NAME_SHOWN] or "An MCP client"


def _form_refusal(username: str, password: str) -> str | None:
    """Why the form cannot be sent to Morningstar, before it counts as an attempt. A colon would
    move part of the password into the username, which the failed sign-in limit counts by.
    """
    if not username or not password:
        return "Enter your username and password."
    if len(username) > _MAX_USERNAME_LENGTH or len(password) > _MAX_PASSWORD_LENGTH:
        return "Your username or password is too long."
    if ":" in username or not username.isprintable():
        return "A Morningstar username has no colon or control characters."
    return None


def _hash(token: str) -> str:
    """Tokens are kept as hashes, so a copy of the database signs nobody in."""
    return hashlib.sha256(token.encode()).hexdigest()


def _field(value: object) -> str:
    """A form value, or empty for a missing field or a file."""
    return value if isinstance(value, str) else ""
