import asyncio
from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager
from contextlib import asynccontextmanager
from contextlib import suppress
from http import HTTPStatus
from http.cookiejar import DefaultCookiePolicy
import logging
import time
from typing import override

from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from fastmcp.server.providers.proxy import ProxyClient
import httpx2
from mcp_openapi.retry import RetryAfterPolicy
from mcp_openapi.retry import RetryPolicy
from pydantic import BaseModel
from pydantic import Field
from pydantic import SecretStr
from pydantic import ValidationError

from morningstar_mcp.shared import RenewToken
from morningstar_mcp.shared import SignOut
from morningstar_mcp.shared import UpstreamCredentials
from morningstar_mcp.shared import UpstreamToken
from morningstar_mcp.upstream.settings import UpstreamSettings

_LOGGER = logging.getLogger(__name__)
TOKEN_PATH = "/token/oauth"
# Morningstar documents a 60-minute lifetime and nothing in its token response to read one from.
TOKEN_SECONDS = 60 * 60
_REFUSED = frozenset({401, 403})
# Only the status of the answer matters, and every server answers an initialize of this version.
_PROTOCOL_VERSION = "2025-06-18"
# A token goes into an Authorization header: a bearer token's characters (RFC 6750 §2.1), and
# no longer than a header value a server takes.
_TOKEN_PATTERN = r"^[A-Za-z0-9\-._~+/]+=*$"
_MAX_TOKEN_LENGTH = 4096
# A token response and an initialize answer are a few hundred bytes; nothing larger is read.
_MAX_ANSWER_BYTES = 64 * 1024
# The redirects that keep the method and body of the initialize POST.
_KEEPS_METHOD = frozenset({307, 308})
_NO_TOKEN = "Morningstar's token response holds no usable token"
_SSE_BOM = b"\xef\xbb\xbf"
_INITIALIZE_ID = 1


class UpstreamError(ToolError):
    """Morningstar failed, or answered in a way that says nothing. It reaches the MCP client, so
    its message holds only a status, a method and our own URL.
    """


class UpstreamUnavailableError(UpstreamError):
    """Morningstar could not answer: unreachable, too slow, rate limited or a 5xx. It says
    nothing about the credentials it was sent.
    """


class _TokenBody(BaseModel):
    access_token: str = Field(pattern=_TOKEN_PATTERN, max_length=_MAX_TOKEN_LENGTH)


class _JsonRpcMessage(BaseModel):
    """Any message a server sends: a response carries an id and a result or an error, and a
    notification or request of its own neither.
    """

    id: int | str | None = None
    result: dict[str, object] | None = None


class _TokenAnswer(BaseModel):
    content_type: str
    body: bytes


class _Session(BaseModel):
    """What an initialize Morningstar did not refuse opened: its session, if it named one."""

    url: str
    id: str | None
    answered: bool


type ProxiedClient = ProxyClient[StreamableHttpTransport]


class Upstream:
    """Morningstar: its token endpoint, which swaps a user's username and password for a bearer
    token, and its MCP server, which takes that token.
    """

    def __init__(
        self,
        http: httpx2.AsyncClient,
        *,
        settings: UpstreamSettings,
        retry_policy: RetryPolicy,
        transport: httpx2.AsyncBaseTransport | None,
    ) -> None:
        self._http: httpx2.AsyncClient = http
        self._mcp_url: str = str(settings.mcp_url)
        self._timeout_seconds: float = settings.timeout_seconds
        self._retry_policy: RetryPolicy = retry_policy
        self._transport: httpx2.AsyncBaseTransport | None = transport

    async def fetch_token(self, credentials: UpstreamCredentials) -> UpstreamToken | None:
        """The token Morningstar issues for `credentials`, or None when it refuses them. Any other
        answer says nothing about the credentials, so it is an UpstreamError.
        """
        issued_at = time.time()
        request = self._http.build_request("POST", TOKEN_PATH)
        auth = httpx2.BasicAuth(credentials.username, credentials.password.get_secret_value())
        try:
            answer = await self._retrying(request, auth)
        except httpx2.HTTPStatusError as error:
            if error.response.status_code in _REFUSED:
                return None
            raise _status_error(error.response.status_code, "POST", error.request.url) from error
        except httpx2.HTTPError as error:
            raise UpstreamUnavailableError(type(error).__name__) from error
        return UpstreamToken(
            value=SecretStr(_token_of(answer)), expires_at=issued_at + TOKEN_SECONDS
        )

    async def has_mcp_access(self, token: UpstreamToken) -> bool:
        """Whether Morningstar's MCP server takes `token`. MCP access is turned on per account, so
        a token alone does not show it. Asks by opening a session, which it closes again.
        """
        try:
            async with asyncio.timeout(self._timeout_seconds):
                session = await self._initialize(token)
        except TimeoutError as error:
            raise UpstreamUnavailableError(
                "Morningstar's MCP server did not answer in time"
            ) from error
        except httpx2.HTTPError as error:
            raise UpstreamUnavailableError(type(error).__name__) from error
        if session is None:
            return False
        if session.id:
            await self._close(session.url, token, session.id)
        if not session.answered:
            raise UpstreamError("Morningstar's MCP server answered the initialize with no result")
        return True

    def mcp_client(
        self, token: UpstreamToken, *, renew: RenewToken, sign_out: SignOut
    ) -> ProxiedClient:
        """A client of Morningstar's MCP server acting as the token's user, for one proxied
        request. It sends this token and none of the headers of the request it serves. When
        Morningstar refuses the token, it retries once with the token `renew` gives, and calls
        `sign_out` when it refuses that one too.
        """
        return ProxyClient(
            StreamableHttpTransport(
                self._mcp_url,
                auth=_RenewingBearer(token, renew=renew, sign_out=sign_out),
                httpx_client_factory=None if self._transport is None else self._mcp_http,
            ),
            forward_incoming_headers=False,
        )

    async def _initialize(self, token: UpstreamToken) -> _Session | None:
        """The session an initialize opened, or None when Morningstar refused the token. Follows
        one redirect that keeps the request and stays on the same origin, as the MCP client does.
        """
        async with self._post_initialize(httpx2.URL(self._mcp_url), token) as response:
            redirect = _same_origin_redirect(response)
            if redirect is None:
                return await _opened_session(response)
        async with self._post_initialize(redirect, token) as response:
            return await _opened_session(response)

    def _post_initialize(
        self, url: httpx2.URL, token: UpstreamToken
    ) -> AbstractAsyncContextManager[httpx2.Response]:
        return self._http.stream(
            "POST",
            url,
            headers={**_bearer(token), "Accept": "application/json, text/event-stream"},
            json={
                "jsonrpc": "2.0",
                "id": _INITIALIZE_ID,
                "method": "initialize",
                "params": {
                    "protocolVersion": _PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "morningstar-mcp", "version": "1"},
                },
            },
        )

    async def _close(self, url: str, token: UpstreamToken, session: str) -> None:
        """A session left open expires on its own, so a close that fails or hangs changes
        nothing.
        """
        with suppress(httpx2.HTTPError, TimeoutError):
            async with asyncio.timeout(self._timeout_seconds):
                await self._http.delete(url, headers={**_bearer(token), "mcp-session-id": session})

    def _mcp_http(
        self,
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
        *,
        follow_redirects: bool = False,
    ) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=self._transport,
            headers=headers,
            timeout=timeout,
            auth=auth,
            follow_redirects=follow_redirects,
        )

    async def _retrying(self, request: httpx2.Request, auth: httpx2.Auth) -> _TokenAnswer:
        return await self._retry_policy.retrying()(self._attempt, request, auth)

    async def _attempt(self, request: httpx2.Request, auth: httpx2.Auth) -> _TokenAnswer:
        response = await self._http.send(request, auth=auth, stream=True)
        try:
            response.raise_for_status()
            return _TokenAnswer(
                content_type=response.headers.get("content-type", ""),
                body=await _read_at_most(response, "token response"),
            )
        finally:
            await response.aclose()


class _RenewingBearer(httpx2.Auth):
    """Sends the user's token, and when Morningstar refuses it, retries once with the next one.
    Every request of one proxied session goes through it, so a renewed token serves the rest.
    Morningstar refusing the renewed token too says the account lost its MCP access, so the user
    is signed out rather than renewed again.
    """

    requires_request_body: bool = True

    def __init__(self, token: UpstreamToken, *, renew: RenewToken, sign_out: SignOut) -> None:
        self._token: UpstreamToken = token
        self._renew: RenewToken = renew
        self._sign_out: SignOut = sign_out
        self._renewed: bool = False

    @override
    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        await request.aread()
        sent = self._token
        request.headers.update(_bearer(sent))
        response = yield request
        if response.status_code not in _REFUSED:
            return
        if sent != self._token:
            # Another request of the session renewed the token after this one was sent.
            request.headers.update(_bearer(self._token))
            response = yield request
            if response.status_code in _REFUSED:
                await self._sign_out(self._token)
            return
        if self._renewed:
            await self._sign_out(self._token)
            return
        renewed = await self._renew(self._token)
        if renewed is None:
            return
        self._token = renewed
        self._renewed = True
        request.headers.update(_bearer(self._token))
        response = yield request
        if response.status_code in _REFUSED:
            await self._sign_out(self._token)


def _bearer(token: UpstreamToken) -> dict[str, str]:
    return {"Authorization": f"Bearer {token.value.get_secret_value()}"}


def _same_origin_redirect(response: httpx2.Response) -> httpx2.URL | None:
    """Where a redirect that keeps the POST leads, when that is on the same origin."""
    location = response.headers.get("location")
    if response.status_code not in _KEEPS_METHOD or location is None:
        return None
    try:
        target = response.request.url.join(location)
    except httpx2.InvalidURL:
        return None
    origin = response.request.url
    if (target.scheme, target.host, target.port) != (origin.scheme, origin.host, origin.port):
        return None
    return target


async def _opened_session(response: httpx2.Response) -> _Session | None:
    if response.status_code in _REFUSED:
        return None
    if not response.is_success:
        raise _status_error(response.status_code, "POST", response.request.url)
    return _Session(
        url=str(response.request.url),
        id=response.headers.get("mcp-session-id"),
        answered=await _initialize_answered(response),
    )


async def _read_at_most(response: httpx2.Response, what: str) -> bytes:
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) > _MAX_ANSWER_BYTES:
            raise UpstreamError(f"Morningstar sent too large a {what}")
    return bytes(body)


async def _initialize_answered(response: httpx2.Response) -> bool:
    """Whether the answer to the initialize holds a result. It comes as JSON, or as an event of
    a stream that may carry notifications and requests of the server's before it (MCP
    2025-06-18). Reads at most `_MAX_ANSWER_BYTES`.
    """
    if "text/event-stream" not in response.headers.get("content-type", ""):
        answer = _initialize_answer(await _read_at_most(response, "initialize answer"))
        return answer is not None and answer.result is not None
    stream = b""
    checked = 0
    async for chunk in response.aiter_bytes():
        stream += chunk
        if len(stream) > _MAX_ANSWER_BYTES:
            raise UpstreamError("Morningstar sent too large an initialize answer")
        events = _complete_events(stream)
        for data in events[checked:]:
            answer = _initialize_answer(data)
            if answer is not None:
                return answer.result is not None
        checked = len(events)
    return False


def _initialize_answer(data: bytes) -> _JsonRpcMessage | None:
    """The message in `data` when it is the response to the initialize, else None."""
    try:
        message = _JsonRpcMessage.model_validate_json(data)
    except ValidationError:
        return None
    return message if message.id == _INITIALIZE_ID else None


def _complete_events(stream: bytes) -> list[bytes]:
    """The data of each complete event so far of a server-sent event stream, but for events that
    carry none, such as a comment or one with only an id or a retry delay.
    """
    # Read whole each time, so a CRLF split across chunks counts once its LF arrives.
    lines = stream.removeprefix(_SSE_BOM).replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    events = [
        b"\n".join(
            line.removeprefix(b"data:").removeprefix(b" ")
            for line in event.split(b"\n")
            if line.startswith(b"data:")
        )
        for event in lines.split(b"\n\n")[:-1]
    ]
    return [data for data in events if data.strip()]


def _token_of(answer: _TokenAnswer) -> str:
    """Morningstar does not document the body, so this takes an OAuth token response or the token
    as plain text, and nothing else, such as a login page.
    """
    try:
        if "json" in answer.content_type:
            return _TokenBody.model_validate_json(answer.body).access_token
        if answer.content_type.startswith("text/plain"):
            text = answer.body.decode(errors="replace").strip()
            return _TokenBody(access_token=text).access_token
    except ValidationError as error:
        raise UpstreamError(_NO_TOKEN) from error
    raise UpstreamError(_NO_TOKEN)


def _status_error(status: int, method: str, url: httpx2.URL) -> UpstreamError:
    """Built from the status code alone: the reason phrase and the body are text Morningstar
    writes, which can name the user.
    """
    try:
        phrase = HTTPStatus(status).phrase
    except ValueError:
        phrase = "Unknown Status"
    message = f"{status} {phrase} for {method} {url.copy_with(query=None)}"
    _LOGGER.warning("%s", message)
    if status == HTTPStatus.TOO_MANY_REQUESTS or status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        return UpstreamUnavailableError(message)
    return UpstreamError(message)


@asynccontextmanager
async def open_upstream(
    settings: UpstreamSettings, transport: httpx2.AsyncBaseTransport | None = None
) -> AsyncGenerator[Upstream]:
    retry = settings.retry
    policy = RetryAfterPolicy(
        max_attempts=retry.max_attempts,
        max_wait_seconds=retry.max_wait_seconds,
        statuses=retry.statuses,
    )
    async with httpx2.AsyncClient(
        base_url=str(settings.api_url).rstrip("/"),
        timeout=settings.timeout_seconds,
        transport=transport,
        headers={"Accept": "application/json"},
    ) as http:
        # Every user's sign-in shares this client, so a cookie one answer sets would reach
        # Morningstar with the next user's credentials.
        http.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        yield Upstream(http, settings=settings, retry_policy=policy, transport=transport)
