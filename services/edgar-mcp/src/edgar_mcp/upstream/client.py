# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
import logging

from fastmcp.exceptions import ToolError
import httpx2
from mcp_openapi.retry import RetryAfterPolicy
from mcp_openapi.retry import RetryPolicy
from pydantic import TypeAdapter
from pydantic import ValidationError

from edgar_mcp.upstream.settings import UpstreamSettings

_LOGGER = logging.getLogger(__name__)
SEC_HOSTS = frozenset({"www.sec.gov", "data.sec.gov", "efts.sec.gov"})


class UpstreamError(ToolError):
    """The upstream failed, or its body does not fit the model. It reaches the MCP client."""


class Upstream:
    """The SEC's client: one `request` for any SEC URL, parsed into a model.

    Each request is retried by `retry_policy`. For a status or header of the upstream's own, such
    as a 502 or `X-RateLimit-Reset`, pass another `mcp_openapi.retry.RetryPolicy`.
    """

    def __init__(self, http: httpx2.AsyncClient, retry_policy: RetryPolicy) -> None:
        self._http: httpx2.AsyncClient = http
        self._retry_policy: RetryPolicy = retry_policy

    async def request[T](
        self,
        url: str,
        adapter: TypeAdapter[T],
        *,
        params: Mapping[str, str | int | float | bool] | None = None,
    ) -> T:
        """GETs `url` and parses the JSON body with `adapter`.

        The SEC serves its data from several hosts, so `url` is absolute, on one of `SEC_HOSTS`
        over https. Anything else is a ValueError. An error status, a transport error or a body
        that does not fit `adapter` is an UpstreamError.
        """
        parsed = httpx2.URL(url)
        if parsed.scheme != "https" or parsed.host not in SEC_HOSTS:
            raise ValueError(f"{url} is not an SEC URL")
        request = self._http.build_request("GET", parsed, params=params)
        content = await self._send(request)
        try:
            return adapter.validate_json(content)
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, problem['loc'])) or 'body'}: {problem['msg']}"
                for problem in error.errors()
            )
            raise UpstreamError(f"Unexpected response: {problems}") from error

    async def _send(self, request: httpx2.Request) -> bytes:
        try:
            return await self._retry_policy.retrying()(self._attempt, request)
        except httpx2.HTTPStatusError as error:
            url = error.request.url.copy_with(query=None)
            status = f"{error.response.status_code} {error.response.reason_phrase}"
            message = f"{status} for {error.request.method} {url}"
            # Not the body: a full-text search error can repeat the query, which may name a client.
            _LOGGER.warning(
                "%s",
                message,
                extra={
                    "content_type": error.response.headers.get("content-type", ""),
                    "body_bytes": len(error.response.content),
                },
            )
            raise UpstreamError(message) from error
        except httpx2.HTTPError as error:
            raise UpstreamError(str(error) or type(error).__name__) from error

    async def _attempt(self, request: httpx2.Request) -> bytes:
        response = await self._http.send(request)
        response.raise_for_status()
        return response.content


@asynccontextmanager
async def open_upstream(
    settings: UpstreamSettings,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncGenerator[Upstream]:
    retry = settings.retry
    policy = RetryAfterPolicy(
        max_attempts=retry.max_attempts,
        max_wait_seconds=retry.max_wait_seconds,
        statuses=retry.statuses,
    )
    async with httpx2.AsyncClient(
        timeout=settings.timeout_seconds,
        transport=transport,
        headers={"User-Agent": settings.user_agent, "Accept-Encoding": "gzip, deflate"},
    ) as http:
        yield Upstream(http, policy)
