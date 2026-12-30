# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

"""The server with fakes in place of the upstream and the stores. The tests build it, and so
does `uv run poe architecture`, which lists its tools.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
import httpx2
from mcp_configs import RateLimitSettings
from mcp_configs import RetrySettings
from pydantic import AnyHttpUrl
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from tests.fake_unique import FakeUnique
from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp import create_server
from unique_workspace_mcp.persistence import Base
from unique_workspace_mcp.persistence import Database
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import UpstreamSettings

SIGNED_IN = UniqueUser(company_id="company-1", user_id="user-1")


def fake_upstream_settings() -> UpstreamSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see.
    Retries never wait.
    """
    return UpstreamSettings(
        api_url=AnyHttpUrl("http://unique-api"),
        upload_url=None,
        user_settings_url=AnyHttpUrl("http://unique/users-service"),
        feature_flags_url=AnyHttpUrl("http://unique/flags-service"),
        timeout_seconds=30,
        transfer_timeout_seconds=30,
        retry=RetrySettings(max_attempts=3, max_wait_seconds=0, statuses=frozenset({429, 503})),
    )


def fake_space_settings() -> contexts.SpaceSettings:
    """Every field given, and nothing waits."""
    return contexts.SpaceSettings(
        max_tools=3,
        cache_seconds=60,
        chats_visible=True,
        auto_approve=False,
        poll_seconds=0,
        wait_seconds=30,
        max_run_seconds=30,
    )


def fake_links(database: Database) -> contexts.Links:
    settings = contexts.TransferSettings(
        link_secret=SecretStr("s" * 32), link_ttl_seconds=900, max_upload_bytes=1000
    )
    return contexts.Links(settings, database, base_url="http://127.0.0.1:8000")


@asynccontextmanager
async def open_fake_persistence() -> AsyncGenerator[Persistence]:
    """SQLite in place of Postgres, which CI does not run."""
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield Persistence(database=async_sessionmaker(engine, expire_on_commit=False))
    await engine.dispose()


def build_server(
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.MockTransport,
    *,
    auth: AuthProvider | None = None,
    rate_limit: RateLimitSettings | None = None,
    spaces: contexts.SpaceSettings | None = None,
) -> FastMCP:
    """Every client of the server shares `persistence`, as the server's clients share the real
    stores.
    """

    @asynccontextmanager
    async def open_persistence() -> AsyncGenerator[Persistence]:
        yield persistence

    return create_server(
        upstream_settings,
        open_persistence,
        upstream_transport,
        auth=auth,
        # It needs `auth`: without a token there is nobody to count a call under.
        rate_limit=rate_limit,
        links=fake_links,
        spaces=spaces or fake_space_settings(),
    )


@asynccontextmanager
async def offline_server() -> AsyncGenerator[FastMCP]:
    async with open_fake_persistence() as persistence:
        yield build_server(
            fake_upstream_settings(), persistence, httpx2.MockTransport(FakeUnique())
        )
