# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

"""The server with fakes in place of the upstream and the stores. The tests build it, and so
does `uv run poe architecture`, which lists its tools.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from cryptography.fernet import Fernet
from fastmcp import FastMCP
import httpx2
from mcp_configs import RetrySettings
from pydantic import AnyHttpUrl
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from morningstar_mcp.mcp import AuthSettings
from morningstar_mcp.mcp import create_server
from morningstar_mcp.persistence import AuthStoreSettings
from morningstar_mcp.persistence import Base
from morningstar_mcp.persistence import Persistence
from morningstar_mcp.persistence import SqlAuthStore
from morningstar_mcp.upstream import UpstreamSettings


def fake_upstream_settings() -> UpstreamSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see.
    Retries never wait.
    """
    return UpstreamSettings(
        api_url=AnyHttpUrl("https://api.example.com"),
        mcp_url=AnyHttpUrl("https://mcp.example.com/mcp"),
        timeout_seconds=30,
        retry=RetrySettings(max_attempts=3, max_wait_seconds=0, statuses=frozenset({429, 503})),
    )


def unanswered_upstream() -> httpx2.AsyncBaseTransport:
    return httpx2.MockTransport(lambda _request: httpx2.Response(404))


BASE_URL = "http://127.0.0.1:8000"
# The one host a hosted client may call back to, besides loopback.
HOSTED_CLIENT_HOST = "claude.ai"


def fake_auth_settings(
    *, store_password: bool = False, redirect_hosts: tuple[str, ...] = (HOSTED_CLIENT_HOST,)
) -> AuthSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see."""
    return AuthSettings(
        store_password=store_password,
        allowed_redirect_hosts=redirect_hosts,
        allowed_redirect_schemes=(),
        extra_redirect_hosts=(),
        max_failed_sign_ins=3,
        failed_sign_in_window_minutes=15,
        access_token_minutes=15,
        refresh_token_days=30,
    )


@asynccontextmanager
async def open_fake_persistence(path: Path | None = None) -> AsyncGenerator[Persistence]:
    """SQLite in place of Postgres, which CI does not run: in memory on one shared connection, or
    in a file at `path`, where sessions that run at once are isolated as they are on Postgres.
    """
    engine = (
        create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        if path is None
        else create_async_engine(f"sqlite+aiosqlite:///{path}")
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    database = async_sessionmaker(engine, expire_on_commit=False)
    key = AuthStoreSettings(encryption_key=SecretStr(Fernet.generate_key().decode()))
    yield Persistence(database=database, auth=SqlAuthStore(database, key))
    await engine.dispose()


def build_server(
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.AsyncBaseTransport,
    *,
    store_password: bool = False,
    redirect_hosts: tuple[str, ...] = (HOSTED_CLIENT_HOST,),
) -> FastMCP:
    """Every client of the server shares `persistence`, as the server's clients share the real
    stores.
    """

    @asynccontextmanager
    async def open_persistence() -> AsyncGenerator[Persistence]:
        yield persistence

    # The calls made here carry no token for the rate limit to count them under.
    return create_server(
        upstream_settings,
        open_persistence,
        upstream_transport,
        auth=fake_auth_settings(store_password=store_password, redirect_hosts=redirect_hosts),
        rate_limit=None,
        base_url=BASE_URL,
    )


@asynccontextmanager
async def offline_server() -> AsyncGenerator[FastMCP]:
    async with open_fake_persistence() as persistence:
        yield build_server(fake_upstream_settings(), persistence, unanswered_upstream())
