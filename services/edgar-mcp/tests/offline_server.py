# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

"""The server with fakes in place of the upstream and the stores. The tests build it, and so
does `uv run poe architecture`, which lists its tools.
"""

from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from datetime import UTC
from pathlib import Path
from tempfile import TemporaryDirectory

from fastmcp import FastMCP
import httpx2
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine

from edgar_mcp.contexts import CompanyFactsSettings
from edgar_mcp.mcp import create_server
from edgar_mcp.mcp import ToolsSettings
from edgar_mcp.persistence import Base
from edgar_mcp.persistence import CompanyFactsEntry
from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import CompletedLoad
from edgar_mcp.persistence import LoadDueRule
from edgar_mcp.persistence import Persistence
from edgar_mcp.persistence import PostgresSignInStateTable
from edgar_mcp.shared import CachedResponse
from edgar_mcp.shared import Lease
from edgar_mcp.shared import SecBusyError
from edgar_mcp.upstream import SecRetrySettings
from edgar_mcp.upstream import UpstreamSettings


def tools_settings(*names: str) -> ToolsSettings:
    """`MCP_TOOLS` naming `names`, whatever the environment says."""
    return ToolsSettings(
        tools=frozenset(names),
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )


ALL_TOOLS = tools_settings(
    "find_company",
    "list_filings",
    "find_metrics",
    "get_financials",
    "get_filing",
    "search_filings",
    "get_metric_across_companies",
    "get_insider_transactions",
    "get_institutional_holdings",
    "get_beneficial_owners",
    "get_fund_holdings",
)

# The tests load company facts themselves, never from the server's lifespan.
COMPANY_FACTS_OFF = CompanyFactsSettings(
    load_enabled=False,
    _env_file=None,  # pyright: ignore[reportCallIssue]
)


def fake_upstream_settings() -> UpstreamSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see.
    Retries never wait.
    """
    return UpstreamSettings(
        user_agent="Example Inc. admin@example.com",
        throttle_pause_seconds=600,
        timeout_seconds=30,
        retry=SecRetrySettings(
            max_attempts=3, max_wait_seconds=0, statuses=frozenset({500, 502, 503, 504})
        ),
    )


def unanswered_upstream() -> httpx2.MockTransport:
    return httpx2.MockTransport(lambda _request: httpx2.Response(404))


class FakeResponseCache:
    """An in-memory `ResponseCacheStore` that keeps every answer with its kind and TTL."""

    def __init__(self) -> None:
        self.responses: dict[str, CachedResponse] = {}
        self.ttls: dict[str, tuple[str, float]] = {}
        self.culls: int = 0

    async def get(self, key: str, /) -> CachedResponse | None:
        return self.responses.get(key)

    async def put(
        self, key: str, response: CachedResponse, /, *, kind: str, ttl_seconds: float
    ) -> None:
        self.responses[key] = response
        self.ttls[key] = (kind, ttl_seconds)

    async def cull(self) -> None:
        self.culls += 1


class FakePacer:
    """A `RequestPacer` that never waits, records each turn and pause, and refuses every turn
    while `busy_for` is set.
    """

    def __init__(self) -> None:
        self.held: list[str] = []
        self.pauses: list[float] = []
        self.busy_for: float | None = None
        self.renewals: int = 0

    @asynccontextmanager
    async def hold(
        self, kind: str, /, *, lease_seconds: float | None = None
    ) -> AsyncGenerator[Lease]:
        del lease_seconds
        if self.busy_for is not None:
            raise SecBusyError(self.busy_for)
        self.held.append(kind)
        yield _FakeLease(self)

    async def pause(self, seconds: float, /) -> None:
        self.pauses.append(seconds)


class _FakeLease:
    def __init__(self, pacer: FakePacer) -> None:
        self._pacer: FakePacer = pacer

    async def renew(self) -> None:
        self._pacer.renewals += 1


class FakeCompanyFactsStore:
    """An in-memory `CompanyFactsStore`. `claimed_elsewhere` stands for another process that
    claims each due load first.
    """

    def __init__(self) -> None:
        self.entries: dict[int, CompanyFactsEntry] = {}
        self.load: CompanyFactsLoad = CompanyFactsLoad()
        self.claimed_elsewhere: bool = False

    async def entry_dates(self) -> dict[int, datetime]:
        return {cik: entry.zip_entry_date for cik, entry in self.entries.items()}

    async def upsert(self, entries: list[CompanyFactsEntry], /) -> None:
        self.entries |= {entry.cik: entry for entry in entries}

    async def last_load(self) -> CompanyFactsLoad:
        return self.load

    async def claim_load(self, rule: LoadDueRule, /, *, started_at: datetime) -> bool:
        if self.claimed_elsewhere or not rule.is_due(self.load):
            return False
        self.load = self.load.model_copy(
            update={
                "attempt_started_at": started_at,
                "attempt_finished_at": None,
                "attempt_error": None,
            }
        )
        return True

    async def finish_load(self, completed: CompletedLoad, /, *, started_at: datetime) -> None:
        self._end_attempt(started_at, completed.model_dump() | {"loaded_at": started_at})

    async def fail_load(self, error: str, /, *, started_at: datetime) -> None:
        self._end_attempt(started_at, {"attempt_error": error})

    def _end_attempt(self, started_at: datetime, values: Mapping[str, object]) -> None:
        if self.load.attempt_started_at == started_at:
            self.load = self.load.model_copy(
                update={**values, "attempt_finished_at": datetime.now(UTC)}
            )


@asynccontextmanager
async def open_fake_persistence() -> AsyncGenerator[Persistence]:
    """SQLite in place of Postgres, which the offline server runs without. A file rather than
    memory, so the rows outlive the server lifespan, which closes every connection on exit.
    """
    with TemporaryDirectory() as folder:
        engine = create_async_engine(f"sqlite+aiosqlite:///{Path(folder) / 'edgar.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        database = async_sessionmaker(engine, expire_on_commit=False)
        yield Persistence(
            database=database,
            sign_in_state=PostgresSignInStateTable(database),
            response_cache=FakeResponseCache(),
            pacer=FakePacer(),
            company_facts=FakeCompanyFactsStore(),
        )
        await engine.dispose()


def build_server(
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.MockTransport,
    *,
    tools: ToolsSettings = ALL_TOOLS,
) -> FastMCP:
    """Every client of the server shares `persistence`, as the server's clients share the real
    stores.
    """
    return create_server(
        upstream_settings,
        persistence,
        upstream_transport,
        tools=tools,
        company_facts=COMPANY_FACTS_OFF,
    )


@asynccontextmanager
async def offline_server() -> AsyncGenerator[FastMCP]:
    async with open_fake_persistence() as persistence:
        yield build_server(fake_upstream_settings(), persistence, unanswered_upstream())
