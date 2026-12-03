# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

from collections.abc import AsyncGenerator, Generator
from typing import cast

from fastmcp import FastMCP
import httpx2
from mcp_configs import ServerSettings
from pydantic import AnyHttpUrl
import pytest

from morningstar_mcp.persistence import Persistence
from morningstar_mcp.upstream import UpstreamSettings
from tests.offline_server import build_server
from tests.offline_server import fake_upstream_settings
from tests.offline_server import open_fake_persistence
from tests.offline_server import unanswered_upstream
from tests.postgres import migrated_database
from tests.postgres import open_postgres_persistence
from tests.postgres import postgres_server


@pytest.fixture
def server_settings() -> ServerSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see."""
    return ServerSettings(
        host="127.0.0.1",
        port=8000,
        mcp_base_url=AnyHttpUrl("http://127.0.0.1:8000"),
        mcp_allowed_origins=[AnyHttpUrl("http://localhost:6274")],
    )


@pytest.fixture
def upstream_settings() -> UpstreamSettings:
    return fake_upstream_settings()


@pytest.fixture
def upstream_transport() -> httpx2.AsyncBaseTransport:
    """Stands in for Morningstar where a test needs no answer from it. `fake_morningstar.py` has
    one that answers.
    """
    return unanswered_upstream()


@pytest.fixture(scope="session")
def postgres_url() -> Generator[str]:
    with postgres_server() as server_url, migrated_database(server_url) as url:
        yield url


@pytest.fixture(params=["sqlite", "postgres"])
def database_url(request: pytest.FixtureRequest) -> str | None:
    """Every test of the stores runs on both: SQLite in memory, and the Postgres the server
    keeps them in.
    """
    if cast(str, request.param) == "sqlite":
        return None
    return cast(str, request.getfixturevalue("postgres_url"))


@pytest.fixture
async def persistence(database_url: str | None) -> AsyncGenerator[Persistence]:
    if database_url is None:
        async with open_fake_persistence() as fake:
            yield fake
    else:
        async with open_postgres_persistence(database_url) as postgres:
            yield postgres


@pytest.fixture
def server(
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.AsyncBaseTransport,
) -> FastMCP:
    return build_server(upstream_settings, persistence, upstream_transport)
