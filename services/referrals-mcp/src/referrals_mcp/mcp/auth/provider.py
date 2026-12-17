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
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp
from starlette.types import Message
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

from referrals_mcp.mcp.auth.settings import ClientAuthSettings

# The caller exchanges its code as soon as the callback receives it.
_AUTHORIZATION_CODE_SECONDS = 60
# `/authorize` needs no secret, so the codes waiting for an exchange are capped. A full store
# refuses new sign-ins rather than drop a waiting code, so a flood cannot break one under way.
_MAX_PENDING_CODES = 1000
_SIGNING_SALT = "referrals-mcp-tokens"
_CHALLENGE = b'Basic realm="token"'


class StaticClientAuthProvider(OAuthProvider):
    """An OAuth server for one hand-registered client with no user sign-in (see the README).
    `authorize` approves at once; the code is useless without the client secret and PKCE.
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
            # `/token` takes Basic auth too, which `_BasicAuthInForm` turns into this.
            token_endpoint_auth_method="client_secret_post",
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
        """FastMCP's routes, with `/token` taking the client's id and secret by Basic auth too."""
        return [
            Route("/token", endpoint=_BasicAuthInForm(route.endpoint), methods=route.methods)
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


class _BasicAuthInForm:
    """Moves the client id and secret of a Basic `Authorization` header into the `/token` form.

    OAuth lets a client send them either way (RFC 6749, section 2.3.1): the Unique MCP Hub uses
    Basic auth, other clients the form, and the Hub leaves the id out of the form. The MCP SDK
    reads the secret from the one place the client is registered for, so the client is registered
    for the form and a Basic request is rewritten into one. The SDK checks the id and the secret
    afterwards. A request that uses both ways, names two clients or repeats a parameter is
    refused, as section 5.2 says.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app: ASGIApp = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = Headers(scope=scope)
        authorization = headers.get("authorization", "")
        if scope["type"] != "http" or authorization.partition(" ")[0].lower() != "basic":
            await self._app(scope, receive, send)
            return
        credentials = _basic_credentials(authorization)
        if credentials is None:
            await _refuse(
                scope,
                receive,
                send,
                error="invalid_client",
                description="The Basic Authorization header does not hold a client id and secret.",
            )
            return
        content_type = headers.get("content-type", "").lower()
        if not content_type.startswith("application/x-www-form-urlencoded"):
            await _refuse(
                scope,
                receive,
                send,
                error="invalid_request",
                description="Send the request as application/x-www-form-urlencoded.",
            )
            return
        form = httpx2.QueryParams((await Request(scope, receive).body()).decode("latin-1"))
        refusal = _form_refusal(form, client_id=credentials[0])
        if refusal is not None:
            error, description = refusal
            await _refuse(scope, receive, send, error=error, description=description)
            return
        client_id, client_secret = credentials
        body = str(form.set("client_id", client_id).set("client_secret", client_secret)).encode()
        raw_headers = [
            (name, value)
            for name, value in headers.raw
            if name not in {b"authorization", b"content-length"}
        ]
        scope = {**scope, "headers": [*raw_headers, (b"content-length", b"%d" % len(body))]}
        await self._app(scope, _replay(body, receive), _challenging(send))


def _basic_credentials(authorization: str) -> tuple[str, str] | None:
    """The id and secret in a Basic `Authorization` header, each form-decoded as section 2.3.1
    asks.
    """
    try:
        decoded = base64.b64decode(authorization.partition(" ")[2], validate=True).decode()
    except binascii.Error, UnicodeDecodeError:
        return None
    encoded_id, separator, encoded_secret = decoded.partition(":")
    client_id, client_secret = _form_decoded(encoded_id), _form_decoded(encoded_secret)
    if not separator or not client_id or not client_secret:
        return None
    return client_id, client_secret


def _form_decoded(value: str) -> str | None:
    """`value` decoded as one form field, or None when it is not one, as with a bare `&`."""
    if "&" in value:
        return None
    return dict(httpx2.QueryParams(f"value={value}").multi_items()).get("value")


def _form_refusal(form: httpx2.QueryParams, *, client_id: str) -> tuple[str, str] | None:
    """Why a form sent with Basic auth is refused, as an error code and description, or None."""
    keys = [key for key, _ in form.multi_items()]
    if len(keys) != len(set(keys)):
        return "invalid_request", "A parameter is repeated."
    if "client_secret" in form:
        return "invalid_request", "Send the client secret one way only."
    if form.get("client_id", client_id) != client_id:
        return "invalid_client", "The client id in the form is not the one in Basic auth."
    return None


def _challenging(send: Send) -> Send:
    """`send`, adding the Basic challenge section 5.2 asks for to a 401 of the SDK's."""

    async def challenge(message: Message) -> None:
        if message["type"] == "http.response.start" and message["status"] == 401:
            message = {
                **message,
                "headers": [*message.get("headers", []), (b"www-authenticate", _CHALLENGE)],
            }
        await send(message)

    return challenge


async def _refuse(
    scope: Scope, receive: Receive, send: Send, *, error: str, description: str
) -> None:
    invalid_client = error == "invalid_client"
    response = JSONResponse(
        {"error": error, "error_description": description},
        status_code=401 if invalid_client else 400,
        headers={
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            **({"WWW-Authenticate": _CHALLENGE.decode()} if invalid_client else {}),
        },
    )
    await response(scope, receive, send)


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
