# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from contextlib import AsyncExitStack
from datetime import datetime
from datetime import UTC
from email.utils import parsedate_to_datetime
from functools import partial
import logging
from pathlib import Path
from weakref import WeakValueDictionary

from fastmcp.exceptions import ToolError
import httpx2
from mcp_openapi.retry import RetryAfterPolicy
from mcp_openapi.retry import RetryPolicy
from pydantic import TypeAdapter
from pydantic import ValidationError

from edgar_mcp.shared import CachedResponse
from edgar_mcp.shared import Lease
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
# The download's lease, renewed while data arrives. A stalled download ends at the read timeout.
_DOWNLOAD_LEASE_SECONDS = 30 * 60
_RENEW_DOWNLOAD_LEASE_EVERY_SECONDS = 60
_DOWNLOAD_CHUNK_BYTES = 1 << 20
# A 1.4 GB file: no limit on the whole read, only on each wait for bytes.
_DOWNLOAD_TIMEOUT = httpx2.Timeout(60)
SEC_HOSTS = frozenset({"www.sec.gov", "data.sec.gov", "efts.sec.gov"})
_COMPANYFACTS_ZIP_URL = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"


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
        parsed = _sec_url(url)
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

    async def download_companyfacts(self, destination: Path) -> datetime:
        """Streams the SEC's nightly companyfacts.zip, about 1.4 GB of every company's XBRL
        facts, to `destination`, uncached, and returns its Last-Modified. It is one request: one
        turn of the pacer, whose lease is renewed while data arrives. An error status or a
        transport error is an UpstreamError, and what was written stays for the caller to delete.
        """
        kind = "bulk_zip"
        request = self._http.build_request("GET", _COMPANYFACTS_ZIP_URL, timeout=_DOWNLOAD_TIMEOUT)
        try:
            async with self._turn(kind, lease_seconds=_DOWNLOAD_LEASE_SECONDS) as lease:
                response = await self._http.send(request, stream=True)
                try:
                    SEC_REQUESTS.labels(kind, str(response.status_code)).inc()
                    if response.status_code in _THROTTLED:
                        await self._throttled(kind, response.status_code)
                    response.raise_for_status()
                    await _stream_to(response, destination, lease=lease)
                finally:
                    await response.aclose()
        except (SecBusyError, httpx2.HTTPError) as error:
            raise _upstream_error(error) from error
        modified = response.headers.get("last-modified")
        return parsedate_to_datetime(modified) if modified else datetime.now(UTC)

    async def _cached(self, url: str, *, kind: str) -> CachedResponse | None:
        cached = await self._cache.get(url)
        if cached is not None:
            SEC_CACHE_LOOKUPS.labels(kind, "hit").inc()
        return cached

    async def _send(self, request: httpx2.Request, *, kind: str) -> CachedResponse:
        try:
            return await self._retry_policy.retrying()(partial(self._attempt, kind=kind), request)
        except (SecBusyError, httpx2.HTTPError) as error:
            raise _upstream_error(error) from error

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
                await self._throttled(kind, response.status_code)
        response.raise_for_status()
        return CachedResponse(
            body=response.content,
            content_type=response.headers.get("content-type", ""),
            fetched_at=datetime.now(UTC),
        )

    @asynccontextmanager
    async def _turn(
        self, kind: str, *, lease_seconds: float | None = None
    ) -> AsyncGenerator[Lease]:
        """The pacer's turn, with how long it took to get it, or to be refused it."""
        loop = asyncio.get_running_loop()
        waiting_since = loop.time()
        async with AsyncExitStack() as turn:
            try:
                lease = await turn.enter_async_context(
                    self._pacer.hold(kind, lease_seconds=lease_seconds)
                )
            finally:
                SEC_PACER_WAIT.labels(kind).observe(loop.time() - waiting_since)
            yield lease

    async def _throttled(self, kind: str, status: int) -> None:
        """Pauses every request of the deployment, then raises `SecBusyError`."""
        SEC_THROTTLED.labels(kind).inc()
        await self._pacer.pause(self._throttle_pause_seconds)
        _LOGGER.error(
            "The SEC throttled this server: every SEC request waits until the pause ends",
            extra={"kind": kind, "status": status, "pause_seconds": self._throttle_pause_seconds},
        )
        raise SecBusyError(self._throttle_pause_seconds)


async def _stream_to(response: httpx2.Response, destination: Path, *, lease: Lease) -> None:
    """Writes the body to `destination` a chunk at a time, renewing `lease` at most once every
    `_RENEW_DOWNLOAD_LEASE_EVERY_SECONDS` while chunks keep arriving.
    """
    loop = asyncio.get_running_loop()
    renewed_at = loop.time()
    with destination.open("wb") as file:
        async for chunk in response.aiter_bytes(_DOWNLOAD_CHUNK_BYTES):
            await asyncio.to_thread(file.write, chunk)
            if loop.time() - renewed_at >= _RENEW_DOWNLOAD_LEASE_EVERY_SECONDS:
                await lease.renew()
                renewed_at = loop.time()


def _sec_url(url: str) -> httpx2.URL:
    parsed = httpx2.URL(url)
    if parsed.scheme != "https" or parsed.host not in SEC_HOSTS:
        raise ValueError(f"{url} is not an SEC URL")
    return parsed


def _upstream_error(error: SecBusyError | httpx2.HTTPError) -> UpstreamError:
    if isinstance(error, SecBusyError):
        return UpstreamError(str(error))
    if isinstance(error, httpx2.HTTPStatusError):
        url = error.request.url.copy_with(query=None)
        status = f"{error.response.status_code} {error.response.reason_phrase}"
        message = f"The SEC answered {status} for GET {url}"
        # Not the body: a full-text search error can repeat the query, which may name a client.
        headers = error.response.headers
        _LOGGER.warning(
            "%s",
            message,
            extra={
                "content_type": headers.get("content-type", ""),
                "body_bytes": headers.get("content-length"),
            },
        )
        return UpstreamError(message)
    return UpstreamError(f"The SEC did not answer: {type(error).__name__}. Try again shortly.")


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
