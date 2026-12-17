import base64
import binascii
import hashlib
import hmac
import secrets
import time
from typing import cast, override
import uuid

from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth import OAuthProvider
from fastmcp.server.auth.jwt_issuer import derive_jwt_key
from fastmcp.server.auth.jwt_issuer import JWTIssuer
import httpx2
from joserfc.errors import JoseError
from mcp.server.auth.provider import AuthorizationCode
from mcp.server.auth.provider import AuthorizationParams
from mcp.server.auth.provider import construct_redirect_uri
from mcp.server.auth.provider import RefreshToken
from mcp.server.auth.provider import RegistrationError
from mcp.server.auth.provider import TokenError
from mcp.server.auth.settings import ClientRegistrationOptions
from mcp.shared.auth import OAuthClientInformationFull
from mcp.shared.auth import OAuthToken
from pydantic import BaseModel
from pydantic import ValidationError
from starlette.datastructures import Headers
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
_SIGNING_SALT = "referrals-mcp-tokens"
_CODE_LABEL = b"referrals-mcp authorization codes"
_CHALLENGE = b'Basic realm="token"'
# A token request is a few short form fields; `/token` is read before the client is known.
_MAX_TOKEN_BODY_BYTES = 16 * 1024


class StaticClientAuthProvider(OAuthProvider):
    """An OAuth server for one hand-registered client with no user sign-in (see the README).
    `authorize` approves at once; the code is useless without the client secret and PKCE.

    A code is the grant itself, sealed, so `/authorize`, which needs no secret, stores nothing.
    Each sign-in gets a grant id of its own, the subject of every token it leads to, refreshed
    ones included, which keeps one sign-in's progress and tasks apart from another's.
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
        self._codes: Fernet = Fernet(
            base64.urlsafe_b64encode(
                hmac.digest(
                    settings.token_signing_key.get_secret_value().encode(),
                    _CODE_LABEL,
                    hashlib.sha256,
                )
            )
        )
        # The grants of the codes already exchanged, until the codes expire: a grant, not the
        # code's text, which Fernet still opens when its base64 is written another way. Only a
        # client with the secret and the PKCE verifier adds one, so the dict stays small. It is
        # in memory, so a restart forgets it: a code exchanged just before one can be exchanged
        # again, by the same client, within its 60 seconds.
        self._used_grants: dict[str, float] = {}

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
        grant = AuthorizationCode(
            # Filled in from the sealed text when the code comes back.
            code="",
            scopes=params.scopes or [],
            expires_at=time.time() + _AUTHORIZATION_CODE_SECONDS,
            client_id=client.client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject=f"g-{secrets.token_urlsafe(16)}",
        )
        code = self._codes.encrypt(grant.model_dump_json().encode()).decode()
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    @override
    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        try:
            sealed = self._codes.decrypt(authorization_code, ttl=_AUTHORIZATION_CODE_SECONDS)
            grant = AuthorizationCode.model_validate_json(sealed)
        except InvalidToken, ValidationError:
            return None
        if grant.client_id != client.client_id or grant.expires_at < time.time():
            return None
        return grant.model_copy(update={"code": authorization_code})

    @override
    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        assert authorization_code.subject is not None, "authorize gives every code a grant"
        now = time.time()
        self._used_grants = {grant: at for grant, at in self._used_grants.items() if at > now}
        if authorization_code.subject in self._used_grants:
            raise TokenError(
                error="invalid_grant", error_description="Authorization code was already used"
            )
        self._used_grants[authorization_code.subject] = authorization_code.expires_at
        return self._issue_tokens(
            client_id=authorization_code.client_id,
            scopes=authorization_code.scopes,
            grant=authorization_code.subject,
        )

    @override
    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        claims = self._verify(refresh_token, token_use="refresh")
        if claims is None or claims.client_id != client.client_id or claims.grant is None:
            return None
        return _GrantRefreshToken(
            token=refresh_token,
            client_id=claims.client_id,
            scopes=claims.scope.split(),
            expires_at=claims.exp,
            grant=claims.grant,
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
        assert isinstance(refresh_token, _GrantRefreshToken), "load_refresh_token made it"
        return self._issue_tokens(
            client_id=refresh_token.client_id,
            scopes=scopes or refresh_token.scopes,
            grant=refresh_token.grant,
        )

    @override
    async def load_access_token(self, token: str) -> AccessToken | None:
        claims = self._verify(token, token_use="access")
        # A token from before sign-ins had grants names the client, which every sign-in shares.
        if claims is None or claims.sub is None or claims.sub == claims.client_id:
            return None
        return AccessToken(
            token=token,
            client_id=claims.client_id,
            scopes=claims.scope.split(),
            expires_at=claims.exp,
            subject=claims.sub,
            claims={"sub": claims.sub},
        )

    @override
    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """Revocation is not offered: tokens are not stored. Rotate the secrets module instead."""

    def _issue_tokens(self, *, client_id: str, scopes: list[str], grant: str) -> OAuthToken:
        issuer = self._require_issuer()
        access_seconds = self._settings.access_token_minutes * 60
        return OAuthToken(
            access_token=issuer.issue_access_token(
                client_id=client_id,
                scopes=scopes,
                jti=str(uuid.uuid4()),
                expires_in=access_seconds,
                subject=grant,
            ),
            token_type="Bearer",
            expires_in=access_seconds,
            scope=" ".join(scopes) or None,
            refresh_token=issuer.issue_refresh_token(
                client_id=client_id,
                scopes=scopes,
                jti=str(uuid.uuid4()),
                expires_in=self._settings.refresh_token_days * 86400,
                grant_id=grant,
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
    """Moves the client id and secret of a Basic `Authorization` header into the `/token` form,
    and refuses a body longer than a token request ever is, since it is read before the client
    is known.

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
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        body = await _capped_body(receive)
        if body is None:
            await _refuse(
                scope,
                receive,
                send,
                error="invalid_request",
                description="The request body is too long.",
                status_code=413,
            )
            return
        headers = Headers(scope=scope)
        authorization = headers.get("authorization", "")
        if authorization.partition(" ")[0].lower() != "basic":
            await self._app(scope, _replay(body, receive), send)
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
        form = httpx2.QueryParams(body.decode("latin-1"))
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


async def _capped_body(receive: Receive) -> bytes | None:
    """The request's body, or None once it passes `_MAX_TOKEN_BODY_BYTES`."""
    chunks: list[bytes] = []
    size = 0
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return b"".join(chunks)
        chunk = cast(bytes, message.get("body", b""))
        size += len(chunk)
        if size > _MAX_TOKEN_BODY_BYTES:
            return None
        chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks)


async def _refuse(
    scope: Scope,
    receive: Receive,
    send: Send,
    *,
    error: str,
    description: str,
    status_code: int | None = None,
) -> None:
    invalid_client = error == "invalid_client"
    response = JSONResponse(
        {"error": error, "error_description": description},
        status_code=status_code or (401 if invalid_client else 400),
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


class _GrantRefreshToken(RefreshToken):
    grant: str


class _Claims(BaseModel):
    client_id: str
    scope: str = ""
    exp: int
    # The sign-in's grant: `sub` in an access token, `grant` in a refresh token.
    sub: str | None = None
    grant: str | None = None
