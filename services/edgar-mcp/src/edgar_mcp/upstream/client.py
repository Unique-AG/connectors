# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextlib import AsyncExitStack
from contextlib import suppress
from datetime import date
from datetime import datetime
from datetime import UTC
from email.utils import parsedate_to_datetime
from functools import partial
import logging
from pathlib import Path
import re
from weakref import WeakValueDictionary

from fastmcp.exceptions import ToolError
import httpx2
from mcp_openapi.retry import RetryAfterPolicy
from mcp_openapi.retry import RetryPolicy
from pydantic import TypeAdapter
from pydantic import ValidationError
import tenacity

from edgar_mcp.shared import CachedResponse
from edgar_mcp.shared import RequestPacer
from edgar_mcp.shared import ResponseCache
from edgar_mcp.shared import SecBusyError
from edgar_mcp.shared import seconds_left
from edgar_mcp.telemetry import SEC_CACHE_LOOKUPS
from edgar_mcp.telemetry import SEC_PACER_WAIT
from edgar_mcp.telemetry import SEC_REQUESTS
from edgar_mcp.telemetry import SEC_THROTTLED
from edgar_mcp.upstream.beneficial_ownership import BeneficialOwnershipReport
from edgar_mcp.upstream.beneficial_ownership import parse_beneficial_ownership
from edgar_mcp.upstream.company_facts import holds_filing
from edgar_mcp.upstream.current_filings import CurrentFilingsPage
from edgar_mcp.upstream.current_filings import parse_current_filings
from edgar_mcp.upstream.filing_index import FilingIndex
from edgar_mcp.upstream.filing_index import parse_filing_index
from edgar_mcp.upstream.filing_summary import FilingReport
from edgar_mcp.upstream.filing_summary import parse_filing_summary
from edgar_mcp.upstream.nport import looks_like_nport
from edgar_mcp.upstream.nport import NportReport
from edgar_mcp.upstream.nport import parse_nport
from edgar_mcp.upstream.nport import parse_series_filings
from edgar_mcp.upstream.nport import SERIES_ID
from edgar_mcp.upstream.nport import SeriesFilings
from edgar_mcp.upstream.ownership import OwnershipDocument
from edgar_mcp.upstream.ownership import parse_ownership
from edgar_mcp.upstream.ownership import ROOT_TAG
from edgar_mcp.upstream.responses import CompanyTicker
from edgar_mcp.upstream.responses import EntityPage
from edgar_mcp.upstream.responses import Fetched
from edgar_mcp.upstream.responses import FilingColumns
from edgar_mcp.upstream.responses import Frame
from edgar_mcp.upstream.responses import FundTicker
from edgar_mcp.upstream.responses import FundTickersFile
from edgar_mcp.upstream.responses import SearchPage
from edgar_mcp.upstream.responses import Submissions
from edgar_mcp.upstream.settings import UpstreamSettings
from edgar_mcp.upstream.thirteen_f import looks_like_information_table
from edgar_mcp.upstream.thirteen_f import parse_cover
from edgar_mcp.upstream.thirteen_f import parse_information_table
from edgar_mcp.upstream.thirteen_f import ThirteenFCover
from edgar_mcp.upstream.thirteen_f import ThirteenFHolding

_LOGGER = logging.getLogger(__name__)
_THROTTLED = frozenset({403, 429})
_DOWNLOAD_CHUNK_BYTES = 1 << 20
# A 1.4 GB file: no limit on the whole read, only on each wait for bytes.
_DOWNLOAD_TIMEOUT = httpx2.Timeout(60)
SEC_HOSTS = frozenset({"www.sec.gov", "data.sec.gov", "efts.sec.gov"})
CURRENT_FILINGS_PAGE = 100
_COMPANYFACTS_ZIP_URL = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
_DAY = 24 * 60 * 60
# A filing never changes: its pages are kept until the cache's size cap evicts them.
_YEAR = 365 * _DAY
_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_HALF_HOUR = 30 * 60
_SEC_ERROR_PAGE = re.compile(
    rb"request rate threshold exceeded|undeclared automated tool", re.IGNORECASE
)
_SEC_ERROR_PAGE_BYTES = 4096
# The latest-filings feed, no longer than the shortest poll: a poll never reads a page an earlier
# poll cached, which would hide the filings that moved onto it.
_MINUTE = 60
_HOUR = 60 * 60
_COMPANY_TICKERS = TypeAdapter(dict[str, CompanyTicker])
_FUND_TICKERS = TypeAdapter(FundTickersFile)
_SUBMISSIONS = TypeAdapter(Submissions)
_FILING_COLUMNS = TypeAdapter(FilingColumns)
_SEARCH_PAGE = TypeAdapter(SearchPage)
_ENTITY_PAGE = TypeAdapter(EntityPage)
_SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"
# Full-text search pages 100 documents at a time, and none past the 10,000th.
SEARCH_PAGE_SIZE = 100
SEARCH_WINDOW = 10_000
_NOT_A_TABLE = "Unexpected answer from the SEC: not a 13F information table"
_NOT_AN_NPORT = "Unexpected answer from the SEC: not an N-PORT report"
_FRAME = TypeAdapter(Frame)
_NOT_FOUND = 404
_NO_FRAME = b'{"data": []}'


class UpstreamError(ToolError):
    """The SEC failed, is busy, or sent a body that does not fit the model. It reaches the MCP
    client. `status` is the SEC's HTTP status, when it answered with an error.
    """

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status: int | None = status


class _NotOwnershipXmlError(UpstreamError):
    def __init__(self) -> None:
        super().__init__("Unexpected answer from the SEC: not an ownership XML")


class _NotFilingSummaryError(UpstreamError):
    def __init__(self) -> None:
        super().__init__("Unexpected answer from the SEC: not a filing summary")


class _NotScheduleXmlError(UpstreamError):
    def __init__(self) -> None:
        super().__init__("Unexpected answer from the SEC: not a Schedule 13D or 13G")


class FilingNotInFactsError(UpstreamError):
    """The SEC's live company facts hold no figure from a filing they were asked to include."""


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

    async def company_tickers(self) -> Fetched[list[CompanyTicker]]:
        """Every company with a listed ticker. Refreshed daily."""
        answer = await self.get_json(
            "https://www.sec.gov/files/company_tickers.json",
            _COMPANY_TICKERS,
            kind="company_tickers",
            ttl_seconds=_DAY,
        )
        return Fetched(value=list(answer.value.values()), fetched_at=answer.fetched_at)

    async def fund_tickers(self) -> Fetched[list[FundTicker]]:
        """Every mutual fund and ETF share class with a ticker. Refreshed daily."""
        answer = await self.get_json(
            "https://www.sec.gov/files/company_tickers_mf.json",
            _FUND_TICKERS,
            kind="fund_tickers",
            ttl_seconds=_DAY,
        )
        funds = [
            FundTicker(cik=cik, series_id=series, class_id=share_class, symbol=symbol)
            for cik, series, share_class, symbol in answer.value.data
        ]
        return Fetched(value=funds, fetched_at=answer.fetched_at)

    async def submissions(self, cik: int) -> Fetched[Submissions]:
        """A company's identity and its newest filings. An unknown CIK is a 404 UpstreamError."""
        return await self.get_json(
            f"https://data.sec.gov/submissions/CIK{cik:010}.json",
            _SUBMISSIONS,
            kind="submissions",
            ttl_seconds=_HALF_HOUR,
        )

    async def submissions_page(self, name: str) -> Fetched[FilingColumns]:
        """A page of a company's older filings, named by its `Submissions` files."""
        return await self.get_json(
            f"https://data.sec.gov/submissions/{name}",
            _FILING_COLUMNS,
            kind="submissions_page",
            ttl_seconds=_HALF_HOUR,
        )

    async def filing_index(self, cik: int, accession: str) -> Fetched[FilingIndex]:
        """A filing's form, dates, 8-K items and documents; an accession not filed is a 404."""
        return await self._get(
            f"{_archive(cik, accession)}/{accession}-index.htm",
            _read_filing_index,
            kind="filing_index",
            ttl_seconds=_YEAR,
        )

    async def filing_summary(self, cik: int, accession: str) -> list[FilingReport]:
        """The reports the SEC renders from a filing's XBRL; a filing without them is a 404."""
        return await self._get_parsed(
            _document(cik, accession, "FilingSummary.xml"),
            _read_filing_summary,
            kind="filing_summary",
            ttl_seconds=_YEAR,
        )

    async def full_text_search(
        self,
        query: str,
        *,
        ciks: list[int],
        forms: list[str],
        since: date | None,
        until: date | None,
        offset: int,
    ) -> Fetched[SearchPage]:
        """A page of full-text search from `offset`, kept 30 min."""
        assert offset % SEARCH_PAGE_SIZE == 0 and 0 <= offset < SEARCH_WINDOW, offset
        parameters = [("q", query)]
        if ciks:
            parameters.append(("ciks", ",".join(f"{cik:010}" for cik in sorted(ciks))))
        if forms:
            parameters.append(("forms", ",".join(sorted(forms))))
        assert until or not since, "the caller fixes an open end date"
        if until:
            parameters.append(("startdt", (since or date(2001, 1, 1)).isoformat()))
            parameters.append(("enddt", until.isoformat()))
        if offset:
            parameters.append(("from", str(offset)))
        return await self.get_json(
            str(httpx2.URL(_SEARCH_URL, params=parameters)),
            _SEARCH_PAGE,
            kind="full_text_search",
            ttl_seconds=_HALF_HOUR,
        )

    async def series_filings(self, series_id: str, *, form: str) -> Fetched[SeriesFilings | None]:
        """A fund series' filings of `form` and its amendments, newest first; None if unknown."""
        assert SERIES_ID.fullmatch(series_id), series_id
        url = httpx2.URL(
            "https://www.sec.gov/cgi-bin/browse-edgar",
            params={
                "action": "getcompany",
                "CIK": series_id,
                "type": form,
                "owner": "include",
                "count": "40",
                "output": "atom",
            },
        )
        try:
            return await self._get(
                str(url), _read_series_filings, kind="series_filings", ttl_seconds=_HALF_HOUR
            )
        except _SeriesPageNotFeedError as page:
            return Fetched(value=None, fetched_at=page.fetched_at)

    async def entity_search(self, name: str) -> Fetched[EntityPage]:
        """The 10 filers whose name best matches every word of `name`, kept for a day."""
        return await self.get_json(
            str(httpx2.URL(_SEARCH_URL, params={"keysTyped": name})),
            _ENTITY_PAGE,
            kind="entity_search",
            ttl_seconds=_DAY,
        )

    async def ownership(self, cik: int, accession: str, file: str) -> OwnershipDocument | None:
        """A Form 3, 4 or 5's ownership XML, such as `form4.xml`; None when the body is not one
        or does not parse as one. A file the filing does not have is a 404 UpstreamError.
        """
        try:
            response = await self._get(
                _document(cik, accession, file),
                _read_ownership_xml,
                kind="ownership",
                ttl_seconds=_YEAR,
            )
        except _NotOwnershipXmlError:
            return None
        try:
            return await asyncio.to_thread(parse_ownership, response.body)
        except ValueError:
            return None

    async def beneficial_ownership(
        self, cik: int, accession: str
    ) -> BeneficialOwnershipReport | None:
        """A Schedule 13D or 13G's `primary_doc.xml`; None when the body is not one."""
        try:
            return await self._get(
                _document(cik, accession, "primary_doc.xml"),
                _read_schedule_xml,
                kind="beneficial_ownership",
                ttl_seconds=_YEAR,
            )
        except _NotScheduleXmlError:
            return None

    async def document(self, cik: int, accession: str, file: str) -> CachedResponse:
        """One document of a filing, as the SEC stores it; a `file` with a path is a ValueError."""
        return await self._get(
            _document(cik, accession, file), _read_document, kind="document", ttl_seconds=_YEAR
        )

    async def thirteen_f_cover(self, cik: int, accession: str, file: str) -> ThirteenFCover:
        """A 13F's cover and summary page, its XML primary document."""
        return await self._get(
            _document(cik, accession, file),
            _read_thirteen_f_cover,
            kind="thirteen_f_cover",
            ttl_seconds=_YEAR,
        )

    async def thirteen_f_table(self, cik: int, accession: str, file: str) -> list[ThirteenFHolding]:
        """Every row of a 13F's information table, in the filer's order."""
        return await self._get_parsed(
            _document(cik, accession, file),
            _read_thirteen_f_table,
            kind="thirteen_f_table",
            ttl_seconds=_YEAR,
        )

    async def nport_report(self, cik: int, accession: str) -> NportReport:
        """A fund's N-PORT report, its XML primary document."""
        return await self._get_parsed(
            _document(cik, accession, "primary_doc.xml"),
            _read_nport,
            kind="nport_report",
            ttl_seconds=_YEAR,
        )

    async def frame(self, concept: str, *, unit: str, period: str) -> Fetched[Frame] | None:
        """Every company's `concept` in `unit` for a calendar `period`, kept a day; None if none."""
        taxonomy, _, tag = concept.partition(":")
        url = (
            f"https://data.sec.gov/api/xbrl/frames/{taxonomy}/{tag}/"
            f"{unit.replace('/', '-per-')}/{period}.json"
        )
        try:
            answer = await self.get_json(url, _FRAME, kind="frame", ttl_seconds=_DAY)
        except UpstreamError as error:
            if error.status != _NOT_FOUND:
                raise
            absent = CachedResponse(
                body=_NO_FRAME, content_type="application/json", fetched_at=datetime.now(UTC)
            )
            # Under the URL's lock, and only over nothing: a call that fetched the frame since
            # keeps its answer.
            async with self._lock(url):
                if await self._cache.get(url) is None:
                    await self._cache.put(url, absent, kind="frame", ttl_seconds=_DAY)
            return None
        return answer if answer.value.data else None

    async def current_filings(self, form: str, *, start: int) -> Fetched[CurrentFilingsPage]:
        """The page of the latest filings of `form` from `start`, newest first, kept a minute."""
        return await self._get(
            "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&owner=include"
            f"&type={form}&start={start}&count={CURRENT_FILINGS_PAGE}&output=atom",
            partial(_read_current_filings, form),
            kind="current_filings",
            ttl_seconds=_MINUTE,
        )

    async def company_facts_live(
        self, cik: int, *, holding: list[str], fetched_after: datetime
    ) -> CachedResponse:
        """A company's facts JSON, kept an hour; refused without `holding` or before a filing."""
        return await self._get(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010}.json",
            partial(_read_company_facts_live, holding, fetched_after),
            kind="company_facts_live",
            ttl_seconds=_HOUR,
        )

    async def get_json[T](
        self, url: str, adapter: TypeAdapter[T], *, kind: str, ttl_seconds: float
    ) -> Fetched[T]:
        """`get`, with the JSON body parsed by `adapter`; a body that does not fit is not cached."""
        return await self._get(
            url, partial(_read_json, adapter), kind=kind, ttl_seconds=ttl_seconds
        )

    async def get(self, url: str, *, kind: str, ttl_seconds: float) -> CachedResponse:
        """The SEC's answer to a GET of `url`, from the cache when it holds one.

        `url` is absolute, https on one of `SEC_HOSTS`; anything else is a ValueError. `kind`
        names the sort of URL, such as `submissions`, for the metrics and the cache. An error
        status, a transport error, or no turn under the SEC budget is an UpstreamError.
        """
        return await self._get(url, _as_is, kind=kind, ttl_seconds=ttl_seconds)

    async def _get[T](
        self,
        url: str,
        read: Callable[[CachedResponse], T],
        *,
        kind: str,
        ttl_seconds: float,
    ) -> T:
        """`read` of the answer to `url`; a body it refuses with an UpstreamError is not cached."""
        # The SEC sometimes reports an error in a 200. `read` runs on the event loop, on cache hits
        # too, so it only checks what is cheap: a large body goes through `_get_parsed`.

        async def read_now(response: CachedResponse) -> T:
            return read(response)

        return await self._get_parsed(url, read_now, kind=kind, ttl_seconds=ttl_seconds)

    async def _get_parsed[T](
        self,
        url: str,
        read: Callable[[CachedResponse], Awaitable[T]],
        *,
        kind: str,
        ttl_seconds: float,
    ) -> T:
        """`_get` with a reader that may parse a large body in a worker thread, before caching."""
        parsed = _sec_url(url)
        # A cached body `read` refuses, such as live facts older than a filing, is fetched again.
        if cached := await self._cached(url, kind=kind):
            with suppress(UpstreamError):
                return await read(cached)
        async with self._lock(url):
            # Another call may have fetched it while this one waited.
            if cached := await self._cached(url, kind=kind):
                with suppress(UpstreamError):
                    return await read(cached)
            SEC_CACHE_LOOKUPS.labels(kind, "miss").inc()
            response = await self._send(self._http.build_request("GET", parsed), kind=kind)
            value = await read(response)
            await self._cache.put(url, response, kind=kind, ttl_seconds=ttl_seconds)
            return value

    def _lock(self, url: str) -> asyncio.Lock:
        """The lock of `url`, which a caller must hold a reference to while it uses it."""
        lock = self._fetching.get(url)
        if lock is None:
            lock = asyncio.Lock()
            self._fetching[url] = lock
        return lock

    async def download_companyfacts(self, destination: Path) -> datetime:
        """Streams the SEC's nightly companyfacts.zip, about 1.4 GB of every company's XBRL
        facts, to `destination`, uncached, and returns its Last-Modified. It is one request: it
        holds a turn of the pacer until the SEC answers, then streams outside it. An error status
        or a transport error is an UpstreamError, and what was written stays for the caller to
        delete.
        """
        kind = "bulk_zip"
        request = self._http.build_request("GET", _COMPANYFACTS_ZIP_URL, timeout=_DOWNLOAD_TIMEOUT)
        try:
            response = await self._start_stream(request, kind=kind)
            try:
                await _stream_to(response, destination)
            finally:
                await response.aclose()
        except (SecBusyError, httpx2.HTTPError) as error:
            raise _upstream_error(error, kind=kind) from error
        modified = response.headers.get("last-modified")
        return parsedate_to_datetime(modified) if modified else datetime.now(UTC)

    async def _cached(self, url: str, *, kind: str) -> CachedResponse | None:
        cached = await self._cache.get(url)
        if cached is not None:
            SEC_CACHE_LOOKUPS.labels(kind, "hit").inc()
        return cached

    async def _send(self, request: httpx2.Request, *, kind: str) -> CachedResponse:
        retrying = self._retry_policy.retrying()
        stop = retrying.stop
        retrying = retrying.copy(stop=lambda state: stop(state) or _sleep_outlasts_the_call(state))
        try:
            return await retrying(partial(self._attempt, kind=kind), request)
        except (SecBusyError, httpx2.HTTPError, TimeoutError) as error:
            raise _upstream_error(error, kind=kind) from error

    async def _attempt(self, request: httpx2.Request, *, kind: str) -> CachedResponse:
        async with self._turn(kind):
            try:
                async with asyncio.timeout(seconds_left()):
                    response = await self._http.send(request)
            except httpx2.HTTPError, TimeoutError:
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

    async def _start_stream(self, request: httpx2.Request, *, kind: str) -> httpx2.Response:
        """Sends `request` in a turn of the pacer and gives the turn back once the SEC has
        answered with its status and headers: the SEC limits how often requests start, not how
        long a body takes, so a long download holds none of the deployment's turns. The response
        is open, its body unread, and the caller closes it.
        """
        response: httpx2.Response | None = None
        try:
            async with self._turn(kind):
                response = await self._http.send(request, stream=True)
                SEC_REQUESTS.labels(kind, str(response.status_code)).inc()
                if response.status_code in _THROTTLED:
                    await self._throttled(kind, response.status_code)
                response.raise_for_status()
        except BaseException:
            # Also when giving the turn back fails, after the SEC answered.
            if response is not None:
                await response.aclose()
            raise
        return response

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

    async def _throttled(self, kind: str, status: int) -> None:
        """Pauses every request of the deployment, then raises `SecBusyError`."""
        SEC_THROTTLED.labels(kind).inc()
        await self._pacer.pause(self._throttle_pause_seconds)
        _LOGGER.error(
            "The SEC throttled this server: every SEC request waits until the pause ends",
            extra={"kind": kind, "status": status, "pause_seconds": self._throttle_pause_seconds},
        )
        raise SecBusyError(self._throttle_pause_seconds)


async def _stream_to(response: httpx2.Response, destination: Path) -> None:
    with destination.open("wb") as file:
        async for chunk in response.aiter_bytes(_DOWNLOAD_CHUNK_BYTES):
            await asyncio.to_thread(file.write, chunk)


def _as_is(response: CachedResponse) -> CachedResponse:
    return response


def _read_json[T](adapter: TypeAdapter[T], response: CachedResponse) -> Fetched[T]:
    try:
        value = adapter.validate_json(response.body)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, problem['loc'])) or 'body'}: {problem['msg']}"
            for problem in error.errors()[:5]
        )
        raise UpstreamError(f"Unexpected answer from the SEC: {problems}") from error
    return Fetched(value=value, fetched_at=response.fetched_at)


def _read_document(response: CachedResponse) -> CachedResponse:
    # A document is HTML, text or XML: a JSON body, or the SEC's rate-limit page, is its error.
    if response.content_type.startswith("application/json") or _SEC_ERROR_PAGE.search(
        response.body[:_SEC_ERROR_PAGE_BYTES]
    ):
        raise UpstreamError("Unexpected answer from the SEC: an error, not the document")
    return response


def _read_filing_index(response: CachedResponse) -> Fetched[FilingIndex]:
    try:
        index = parse_filing_index(response.body)
    except ValueError as error:
        raise UpstreamError("Unexpected answer from the SEC: not a filing index") from error
    return Fetched(value=index, fetched_at=response.fetched_at)


def _read_thirteen_f_cover(response: CachedResponse) -> ThirteenFCover:
    try:
        return parse_cover(response.body)
    except ValueError as error:
        raise UpstreamError("Unexpected answer from the SEC: not a 13F cover page") from error


async def _read_thirteen_f_table(response: CachedResponse) -> list[ThirteenFHolding]:
    # Up to about 9 MB: parsed in a worker thread once a cheap check passes, before caching.
    if not looks_like_information_table(response.body):
        raise UpstreamError(_NOT_A_TABLE)
    try:
        return await asyncio.to_thread(parse_information_table, response.body)
    except ValueError as error:
        raise UpstreamError(_NOT_A_TABLE) from error


async def _read_nport(response: CachedResponse) -> NportReport:
    # About 0.5 MB for an index fund, more for a bond fund: parsed in a worker thread, before
    # caching.
    if not looks_like_nport(response.body):
        raise UpstreamError(_NOT_AN_NPORT)
    try:
        return await asyncio.to_thread(parse_nport, response.body)
    except ValueError as error:
        raise UpstreamError(_NOT_AN_NPORT) from error


def _document(cik: int, accession: str, file: str) -> str:
    if not _FILE_NAME.fullmatch(file):
        raise ValueError(f"{file} is not a document name")
    return f"{_archive(cik, accession)}/{file}"


class _SeriesPageNotFeedError(UpstreamError):
    """The SEC answered a series with its HTML page, not a feed. Raised so it isn't cached."""

    def __init__(self, fetched_at: datetime) -> None:
        super().__init__("The SEC answered with a page, not a filing feed")
        self.fetched_at: datetime = fetched_at


def _read_series_filings(response: CachedResponse) -> Fetched[SeriesFilings | None]:
    # The SEC answers an unknown series with its HTML search page, but it sends that page for
    # other reasons too, so no answer is kept.
    if response.content_type.startswith("text/html"):
        raise _SeriesPageNotFeedError(response.fetched_at)
    try:
        filings = parse_series_filings(response.body)
    except ValueError as error:
        raise UpstreamError("Unexpected answer from the SEC: not a filing feed") from error
    return Fetched(value=filings, fetched_at=response.fetched_at)


def _read_ownership_xml(response: CachedResponse) -> CachedResponse:
    # The rate-limit page is the SEC's error, not a form without its XML: the call fails rather
    # than skipping the form.
    if _SEC_ERROR_PAGE.search(response.body[:_SEC_ERROR_PAGE_BYTES]):
        raise UpstreamError("Unexpected answer from the SEC: an error, not the ownership XML")
    if ROOT_TAG not in response.body:
        raise _NotOwnershipXmlError
    return response


async def _read_filing_summary(response: CachedResponse) -> list[FilingReport]:
    # Parsed whole before it is cached: a cut body, or an error page, is not kept.
    body = response.body
    if b"<FilingSummary" not in body[:1024] or not body.rstrip().endswith(b"</FilingSummary>"):
        raise _NotFilingSummaryError
    try:
        return await asyncio.to_thread(parse_filing_summary, body)
    except ValueError as error:
        raise _NotFilingSummaryError from error


def _read_schedule_xml(response: CachedResponse) -> BeneficialOwnershipReport:
    # Parsed before the body is cached. A schedule is tens of kB at most and parses in under a
    # millisecond, so unlike a large body it can be parsed on the event loop.
    try:
        return parse_beneficial_ownership(response.body)
    except ValueError as error:
        raise _NotScheduleXmlError from error


def _read_current_filings(form: str, response: CachedResponse) -> Fetched[CurrentFilingsPage]:
    try:
        page = parse_current_filings(response.body, form=form)
    except ValueError as error:
        raise UpstreamError("Unexpected answer from the SEC: not a feed of filings") from error
    return Fetched(value=page, fetched_at=response.fetched_at)


def _read_company_facts_live(
    holding: list[str], fetched_after: datetime, response: CachedResponse
) -> CachedResponse:
    # Fetched before the newest filing was accepted, as for an amendment `holding` leaves out.
    if response.fetched_at < fetched_after:
        raise UpstreamError("The company facts read predate the filing")
    if not response.body.startswith(b"{"):
        raise UpstreamError("Unexpected answer from the SEC: not company facts")
    if not all(holds_filing(response.body, accession) for accession in holding):
        raise FilingNotInFactsError("The SEC's company facts don't include the filing")
    return response


def _archive(cik: int, accession: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"


def _sec_url(url: str) -> httpx2.URL:
    parsed = httpx2.URL(url)
    if parsed.scheme != "https" or parsed.host not in SEC_HOSTS:
        raise ValueError(f"{url} is not an SEC URL")
    return parsed


def _sleep_outlasts_the_call(state: tenacity.RetryCallState) -> bool:
    """Stops retrying when the wait before the next attempt would use up the call's time."""
    call_left = seconds_left()
    return call_left is not None and state.upcoming_sleep >= call_left


def _upstream_error(
    error: SecBusyError | httpx2.HTTPError | TimeoutError, *, kind: str
) -> UpstreamError:
    if isinstance(error, SecBusyError):
        return UpstreamError(str(error))
    if isinstance(error, TimeoutError):
        return UpstreamError("The SEC did not answer in the time this call has. Try again shortly.")
    if isinstance(error, httpx2.HTTPStatusError):
        url = error.request.url.copy_with(query=None)
        status = error.response.status_code
        # Neither the URL's path, which names the company asked about, nor the body: a full-text
        # search error can repeat the query, which may name a client.
        headers = error.response.headers
        _LOGGER.warning(
            "The SEC answered with an error status",
            extra={
                "kind": kind,
                "status": status,
                "host": url.host,
                "content_type": headers.get("content-type", ""),
                "body_bytes": headers.get("content-length"),
            },
        )
        reason = error.response.reason_phrase
        return UpstreamError(f"The SEC answered {status} {reason} for GET {url}", status=status)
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
