# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

"""The server with fakes in place of the upstream and the stores. The tests build it, and so
does `uv run poe architecture`, which lists its tools.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from fastmcp import FastMCP
import httpx2
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine

from edgar_mcp.mcp import create_server
from edgar_mcp.mcp import ToolsSettings
from edgar_mcp.persistence import Base
from edgar_mcp.persistence import Persistence
from edgar_mcp.persistence import PostgresSignInStateTable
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


def fake_upstream_settings() -> UpstreamSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see.
    Retries never wait.
    """
    return UpstreamSettings(
        user_agent="Example Inc. admin@example.com",
        requests_per_second=10,
        max_concurrent_requests=4,
        lease_seconds=300,
        tool_wait_seconds=15,
        throttle_pause_seconds=600,
        timeout_seconds=30,
        retry=SecRetrySettings(
            max_attempts=3, max_wait_seconds=0, statuses=frozenset({500, 502, 503, 504})
        ),
    )


def unanswered_upstream() -> httpx2.MockTransport:
    return httpx2.MockTransport(lambda _request: httpx2.Response(404))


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
        yield Persistence(database=database, sign_in_state=PostgresSignInStateTable(database))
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
    return create_server(upstream_settings, persistence, upstream_transport, tools=tools)


@asynccontextmanager
async def offline_server() -> AsyncGenerator[FastMCP]:
    async with open_fake_persistence() as persistence:
        yield build_server(fake_upstream_settings(), persistence, unanswered_upstream())
