import asyncio
from importlib.metadata import version
import logging

from fastmcp.exceptions import ToolError
import httpx2
from mcp_openapi.retry import RetryPolicy
from pydantic import AnyHttpUrl
from pydantic import TypeAdapter
from pydantic import ValidationError

from swiss_registry_mcp.shared import may_retry

_LOGGER = logging.getLogger(__name__)
# The largest Zefix detail seen is 17 kB, a 500-row search 211 kB, a SHAB notice 124k chars.
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_CONNECTIONS = 5
_NOT_FOUND = 404
# The service's own name and version, from its package rather than written here.
_PACKAGE = __name__.partition(".")[0]
USER_AGENT = f"{_PACKAGE.replace('_', '-')}/{version(_PACKAGE)}"


class UpstreamError(ToolError):
    """Zefix or SHAB failed, or its body does not fit the model. It reaches the MCP client."""


class UpstreamNotFoundError(UpstreamError):
    """The upstream answered 404."""


def open_http(
    api_url: AnyHttpUrl, timeout_seconds: float, transport: httpx2.AsyncBaseTransport | None
) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        base_url=str(api_url).rstrip("/"),
        timeout=timeout_seconds,
        transport=transport,
        # A redirect is an error status: the client only talks to the host in its settings.
        follow_redirects=False,
        limits=httpx2.Limits(max_connections=_MAX_CONNECTIONS),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )


async def fetch(
    http: httpx2.AsyncClient, retry_policy: RetryPolicy, request: httpx2.Request, *, deadline: float
) -> bytes:
    """The body of `request`, retried by `retry_policy` for at most `deadline` seconds in all.
    Errors name the status, method and URL without its query, and never the body.
    """
    url = request.url.copy_with(query=None)
    attempts = 0

    async def attempt() -> bytes:
        nonlocal attempts
        attempts += 1
        if attempts > 1 and not may_retry():
            raise UpstreamError(f"The request cap stopped a retry of {request.method} {url}")
        return await _attempt(http, request)

    try:
        async with asyncio.timeout(deadline):
            return await retry_policy.retrying()(attempt)
    except TimeoutError as error:
        _LOGGER.warning(
            "Upstream request timed out",
            extra={"method": request.method, "url": str(url), "deadline": deadline},
            exc_info=True,
        )
        raise UpstreamError(f"{request.method} {url} took longer than {deadline:g} s") from error
    except httpx2.HTTPStatusError as error:
        status = f"{error.response.status_code} {error.response.reason_phrase}"
        message = f"{status} for {request.method} {url}"
        if error.response.status_code == _NOT_FOUND:
            raise UpstreamNotFoundError(message) from error
        _LOGGER.warning(
            "Upstream request returned an error status",
            extra={
                "method": request.method,
                "url": str(url),
                "status": error.response.status_code,
            },
        )
        raise UpstreamError(message) from error
    except httpx2.HTTPError as error:
        _LOGGER.warning(
            "Upstream request failed",
            extra={"method": request.method, "url": str(url)},
            exc_info=True,
        )
        raise UpstreamError(f"{type(error).__name__} for {request.method} {url}") from error


def parse[T](adapter: TypeAdapter[T], content: bytes) -> T:
    try:
        return adapter.validate_json(content)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, problem['loc'])) or 'body'}: {problem['msg']}"
            for problem in error.errors()
        )
        raise UpstreamError(f"Unexpected response: {problems}") from error


async def _attempt(http: httpx2.AsyncClient, request: httpx2.Request) -> bytes:
    response = await http.send(request, stream=True)
    try:
        response.raise_for_status()
        content = bytearray()
        async for chunk in response.aiter_bytes():
            content += chunk
            if len(content) > _MAX_RESPONSE_BYTES:
                raise UpstreamError(
                    f"{request.url.host} sent more than {_MAX_RESPONSE_BYTES} bytes for "
                    f"{request.method} {request.url.path}"
                )
        return bytes(content)
    finally:
        await response.aclose()
