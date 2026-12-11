import base64
import binascii
import hmac
import secrets
import time
from typing import override
import uuid

from fastmcp.server.auth import AccessToken
from fastmcp.server.auth import OAuthProvider
from fastmcp.server.auth.jwt_issuer import derive_jwt_key
from fastmcp.server.auth.jwt_issuer import JWTIssuer
import httpx2
from joserfc.errors import JoseError
from mcp.server.auth.provider import AuthorizationCode
from mcp.server.auth.provider import AuthorizationParams
from mcp.server.auth.provider import AuthorizeError
from mcp.server.auth.provider import construct_redirect_uri
from mcp.server.auth.provider import RefreshToken
from mcp.server.auth.provider import RegistrationError
from mcp.server.auth.provider import TokenError
from mcp.server.auth.settings import ClientRegistrationOptions
from mcp.shared.auth import OAuthClientInformationFull
from mcp.shared.auth import OAuthToken
from pydantic import BaseModel
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.routing import Route
from starlette.types import ASGIApp
from starlette.types import Message
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

from public_sources_mcp.mcp.auth.settings import ClientAuthSettings

# The caller exchanges its code as soon as the callback receives it.
_AUTHORIZATION_CODE_SECONDS = 60
# `/authorize` needs no secret, so the codes waiting for an exchange are capped. A full store
# refuses new sign-ins rather than drop a waiting code, so a flood cannot break one under way.
_MAX_PENDING_CODES = 1000
_SIGNING_SALT = "public-sources-mcp-tokens"


class StaticClientAuthProvider(OAuthProvider):
    """An OAuth server with one client, registered by hand on both sides, and no user sign-in.

    The caller is a company, not a person: every user of its MCP client shares one login. So
    `authorize` approves at once, and only sends the code to a registered redirect URI. The code
    is worth nothing without the client secret and the PKCE verifier at `/token`.

    Tokens are signed JWTs whose subject is the client id, so they outlive a restart. Only the
    short-lived authorization codes are kept in memory.
    """

    def __init__(self, *, base_url: str, settings: ClientAuthSettings) -> None:
        super().__init__(
            base_url=base_url,
            client_registration_options=ClientRegistrationOptions(enabled=False),
        )
        self._settings: ClientAuthSettings = settings
        self._client: OAuthClientInformationFull = OAuthClientInformationFull(
            client_id=settings.client_id,
            client_secret=settings.client_secret.get_secret_value(),
            redirect_uris=settings.redirect_uris,
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method=settings.token_endpoint_auth_method,
        )
        self._signing_key: bytes = derive_jwt_key(
            high_entropy_material=settings.token_signing_key.get_secret_value(),
            salt=_SIGNING_SALT,
        )
        self._issuer: JWTIssuer | None = None
        self._codes: dict[str, AuthorizationCode] = {}

    @override
    def set_mcp_path(self, mcp_path: str | None) -> None:
        """Tokens name the MCP endpoint as their audience, which is known only from here on."""
        super().set_mcp_path(mcp_path)
        self._issuer = JWTIssuer(
            issuer=str(self.issuer_url),
            audience=str(self._resource_url),
            signing_key=self._signing_key,
        )

    @override
    def get_routes(self, mcp_path: str | None = None) -> list[Route]:
        """FastMCP's routes, with `/token` taking the client id from Basic auth too."""
        return [
            Route("/token", endpoint=_ClientIdFromBasicAuth(route.endpoint), methods=route.methods)
            if route.path == "/token"
            else route
            for route in super().get_routes(mcp_path)
        ]

    @override
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        if hmac.compare_digest(client_id.encode(), self._settings.client_id.encode()):
            return self._client
        return None

    @override
    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        raise RegistrationError(
            error="invalid_client_metadata",
            error_description="This server has one client, registered by hand.",
        )

    @override
    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        assert client.client_id is not None, "the one client has an id"
        now = time.time()
        self._codes = {code: grant for code, grant in self._codes.items() if grant.expires_at > now}
        if len(self._codes) >= _MAX_PENDING_CODES:
            raise AuthorizeError(
                error="temporarily_unavailable",
                error_description="Too many sign-ins are waiting. Try again in a minute.",
            )
        code = secrets.token_urlsafe(32)
        self._codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=now + _AUTHORIZATION_CODE_SECONDS,
            client_id=client.client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject=client.client_id,
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    @override
    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        grant = self._codes.get(authorization_code)
        if grant is None or grant.client_id != client.client_id or grant.expires_at < time.time():
            return None
        return grant

    @override
    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        if self._codes.pop(authorization_code.code, None) is None:
            raise TokenError(
                error="invalid_grant", error_description="Authorization code was already used"
            )
        return self._issue_tokens(
            client_id=authorization_code.client_id, scopes=authorization_code.scopes
        )

    @override
    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        claims = self._verify(refresh_token, token_use="refresh")
        if claims is None or claims.client_id != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=claims.client_id,
            scopes=claims.scope.split(),
            expires_at=claims.exp,
        )

    @override
    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        """Issues the next pair. The client must still send its secret to `/token`, so a refresh
        token alone signs nobody in.
        """
        if not set(scopes) <= set(refresh_token.scopes):
            raise TokenError(
                error="invalid_scope",
                error_description="The requested scopes exceed those granted",
            )
        return self._issue_tokens(
            client_id=refresh_token.client_id, scopes=scopes or refresh_token.scopes
        )

    @override
    async def load_access_token(self, token: str) -> AccessToken | None:
        claims = self._verify(token, token_use="access")
        if claims is None:
            return None
        return AccessToken(
            token=token,
            client_id=claims.client_id,
            scopes=claims.scope.split(),
            expires_at=claims.exp,
            subject=claims.client_id,
            claims={"sub": claims.client_id},
        )

    @override
    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """Revocation is not offered: tokens are not stored. Rotate the secrets module instead."""

    def _issue_tokens(self, *, client_id: str, scopes: list[str]) -> OAuthToken:
        issuer = self._require_issuer()
        access_seconds = self._settings.access_token_minutes * 60
        return OAuthToken(
            access_token=issuer.issue_access_token(
                client_id=client_id,
                scopes=scopes,
                jti=str(uuid.uuid4()),
                expires_in=access_seconds,
                subject=client_id,
            ),
            token_type="Bearer",
            expires_in=access_seconds,
            scope=" ".join(scopes) or None,
            refresh_token=issuer.issue_refresh_token(
                client_id=client_id,
                scopes=scopes,
                jti=str(uuid.uuid4()),
                expires_in=self._settings.refresh_token_days * 86400,
            ),
        )

    def _verify(self, token: str, *, token_use: str) -> _Claims | None:
        """The token's claims, or None for a token this server did not sign for its client, or
        one that expired or is of the other use.
        """
        try:
            payload = self._require_issuer().verify_token(token, expected_token_use=token_use)
            claims = _Claims.model_validate(payload)
        except JoseError, ValueError:
            return None
        if claims.client_id != self._settings.client_id:
            return None
        return claims

    def _require_issuer(self) -> JWTIssuer:
        assert self._issuer is not None, "FastMCP sets the MCP path before serving a request"
        return self._issuer


class _ClientIdFromBasicAuth:
    """Copies the client id from a Basic `Authorization` header into a `/token` form without one.

    A client_secret_basic client may send its id in the header alone, and the Unique MCP Hub
    does. The MCP SDK reads the id from the form only and answers such a request with "Missing
    client_id". It still checks the id and the secret itself afterwards.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app: ASGIApp = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        client_id = _basic_client_id(headers.get("authorization"))
        is_form = headers.get("content-type", "").startswith("application/x-www-form-urlencoded")
        if client_id is None or not is_form:
            await self._app(scope, receive, send)
            return
        body = await Request(scope, receive).body()
        form = httpx2.QueryParams(body.decode("latin-1"))
        if "client_id" not in form:
            body = str(form.set("client_id", client_id)).encode()
        raw_headers = [(name, value) for name, value in headers.raw if name != b"content-length"]
        scope = {**scope, "headers": [*raw_headers, (b"content-length", b"%d" % len(body))]}
        await self._app(scope, _replay(body, receive), send)


def _basic_client_id(authorization: str | None) -> str | None:
    scheme, _, encoded = (authorization or "").partition(" ")
    if scheme.lower() != "basic":
        return None
    try:
        decoded = base64.b64decode(encoded, validate=True).decode()
    except binascii.Error, UnicodeDecodeError:
        return None
    client_id, separator, _ = decoded.partition(":")
    return client_id if separator and client_id else None


def _replay(body: bytes, receive: Receive) -> Receive:
    """Hands the app `body`, then whatever the client sends next, such as a disconnect."""
    pending: list[Message] = [{"type": "http.request", "body": body, "more_body": False}]

    async def replay() -> Message:
        return pending.pop() if pending else await receive()

    return replay


class _Claims(BaseModel):
    client_id: str
    scope: str = ""
    exp: int
