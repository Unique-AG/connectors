# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from contextlib import AsyncExitStack
from datetime import datetime
from datetime import UTC
from functools import partial
import logging
from weakref import WeakValueDictionary

from fastmcp.exceptions import ToolError
import httpx2
from mcp_openapi.retry import RetryAfterPolicy
from mcp_openapi.retry import RetryPolicy
from pydantic import TypeAdapter
from pydantic import ValidationError

from edgar_mcp.shared import CachedResponse
from edgar_mcp.shared import RequestPacer
from edgar_mcp.shared import ResponseCache
from edgar_mcp.shared import SecBusyError
from edgar_mcp.telemetry import SEC_CACHE_LOOKUPS
from edgar_mcp.telemetry import SEC_PACER_WAIT
from edgar_mcp.telemetry import SEC_REQUESTS
from edgar_mcp.telemetry import SEC_THROTTLED
from edgar_mcp.upstream.settings import UpstreamSettings

_LOGGER = logging.getLogger(__name__)
_THROTTLED = frozenset({403, 429})
SEC_HOSTS = frozenset({"www.sec.gov", "data.sec.gov", "efts.sec.gov"})


class UpstreamError(ToolError):
    """The SEC failed, is busy, or sent a body that does not fit the model. It reaches the MCP
    client.
    """


class Upstream:
    """The SEC's client. Every answer is read from the cache first; a miss is fetched once per
    URL at a time in this process, inside the deployment's pacer, and cached for `ttl_seconds`.

    Ours rather than edgartools, which sends its requests itself under a limit counted in each
    process. Its requests would skip the pacer and the cache, so the replicas and processes
    together could go over the SEC's 10 requests a second for the whole company. It also brings
    pandas and pyarrow, which nothing here needs.
    """

    def __init__(
        self,
        http: httpx2.AsyncClient,
        retry_policy: RetryPolicy,
        *,
        cache: ResponseCache,
        pacer: RequestPacer,
        throttle_pause_seconds: float,
    ) -> None:
        self._http: httpx2.AsyncClient = http
        self._retry_policy: RetryPolicy = retry_policy
        self._cache: ResponseCache = cache
        self._pacer: RequestPacer = pacer
        self._throttle_pause_seconds: float = throttle_pause_seconds
        # One lock per URL being fetched, dropped once no caller holds it.
        self._fetching: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def get_json[T](
        self, url: str, adapter: TypeAdapter[T], *, kind: str, ttl_seconds: float
    ) -> T:
        """`get`, with the JSON body parsed by `adapter`. A body that does not fit is an
        UpstreamError.
        """
        response = await self.get(url, kind=kind, ttl_seconds=ttl_seconds)
        try:
            return adapter.validate_json(response.body)
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, problem['loc'])) or 'body'}: {problem['msg']}"
                for problem in error.errors()[:5]
            )
            raise UpstreamError(f"Unexpected answer from the SEC: {problems}") from error

    async def get(self, url: str, *, kind: str, ttl_seconds: float) -> CachedResponse:
        """The SEC's answer to a GET of `url`, from the cache when it holds one.

        `url` is absolute, https on one of `SEC_HOSTS`; anything else is a ValueError. `kind`
        names the sort of URL, such as `submissions`, for the metrics and the cache. An error
        status, a transport error, or no turn under the SEC budget is an UpstreamError.
        """
        parsed = httpx2.URL(url)
        if parsed.scheme != "https" or parsed.host not in SEC_HOSTS:
            raise ValueError(f"{url} is not an SEC URL")
        if cached := await self._cached(url, kind=kind):
            return cached
        lock = self._fetching.get(url)
        if lock is None:
            lock = asyncio.Lock()
            self._fetching[url] = lock
        async with lock:
            # Another call may have fetched it while this one waited.
            if cached := await self._cached(url, kind=kind):
                return cached
            SEC_CACHE_LOOKUPS.labels(kind, "miss").inc()
            response = await self._send(self._http.build_request("GET", parsed), kind=kind)
            await self._cache.put(url, response, kind=kind, ttl_seconds=ttl_seconds)
            return response

    async def _cached(self, url: str, *, kind: str) -> CachedResponse | None:
        cached = await self._cache.get(url)
        if cached is not None:
            SEC_CACHE_LOOKUPS.labels(kind, "hit").inc()
        return cached

    async def _send(self, request: httpx2.Request, *, kind: str) -> CachedResponse:
        try:
            return await self._retry_policy.retrying()(partial(self._attempt, kind=kind), request)
        except SecBusyError as error:
            raise UpstreamError(str(error)) from error
        except httpx2.HTTPStatusError as error:
            url = error.request.url.copy_with(query=None)
            status = f"{error.response.status_code} {error.response.reason_phrase}"
            message = f"The SEC answered {status} for GET {url}"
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
            raise UpstreamError(
                f"The SEC did not answer: {type(error).__name__}. Try again shortly."
            ) from error

    async def _attempt(self, request: httpx2.Request, *, kind: str) -> CachedResponse:
        async with self._turn(kind):
            try:
                response = await self._http.send(request)
            except httpx2.HTTPError:
                SEC_REQUESTS.labels(kind, "0").inc()
                raise
            SEC_REQUESTS.labels(kind, str(response.status_code)).inc()
            # Paused while the turn is still held, so no waiting call takes it in between.
            if response.status_code in _THROTTLED:
                SEC_THROTTLED.labels(kind).inc()
                await self._pacer.pause(self._throttle_pause_seconds)
                _LOGGER.error(
                    "The SEC throttled this server: every SEC request waits until the pause ends",
                    extra={
                        "kind": kind,
                        "status": response.status_code,
                        "pause_seconds": self._throttle_pause_seconds,
                    },
                )
                raise SecBusyError(self._throttle_pause_seconds)
        response.raise_for_status()
        return CachedResponse(
            body=response.content,
            content_type=response.headers.get("content-type", ""),
            fetched_at=datetime.now(UTC),
        )

    @asynccontextmanager
    async def _turn(self, kind: str) -> AsyncGenerator[None]:
        """The pacer's turn, with how long it took to get it, or to be refused it."""
        loop = asyncio.get_running_loop()
        waiting_since = loop.time()
        async with AsyncExitStack() as turn:
            try:
                await turn.enter_async_context(self._pacer.hold(kind))
            finally:
                SEC_PACER_WAIT.labels(kind).observe(loop.time() - waiting_since)
            yield


@asynccontextmanager
async def open_upstream(
    settings: UpstreamSettings,
    transport: httpx2.AsyncBaseTransport | None = None,
    *,
    cache: ResponseCache,
    pacer: RequestPacer,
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
        headers={"User-Agent": settings.user_agent},
    ) as http:
        yield Upstream(
            http,
            policy,
            cache=cache,
            pacer=pacer,
            throttle_pause_seconds=settings.throttle_pause_seconds,
        )
