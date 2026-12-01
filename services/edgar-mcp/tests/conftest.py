# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

from collections.abc import AsyncGenerator, Awaitable, Callable

from fastmcp import Client
from fastmcp import FastMCP
import httpx2
from mcp_configs import ServerSettings
from pydantic import AnyHttpUrl
import pytest

from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import UpstreamSettings
from tests.fake_sec import FakeSec
from tests.offline_server import build_server
from tests.offline_server import fake_upstream_settings
from tests.offline_server import open_fake_persistence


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
def sec() -> FakeSec:
    return FakeSec()


@pytest.fixture
def upstream_transport(sec: FakeSec) -> httpx2.MockTransport:
    """Stands in for the SEC, with `sec`'s answers."""
    return httpx2.MockTransport(sec)


@pytest.fixture
async def persistence() -> AsyncGenerator[Persistence]:
    async with open_fake_persistence() as fake:
        yield fake


@pytest.fixture
def server(
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.MockTransport,
) -> FastMCP:
    return build_server(upstream_settings, persistence, upstream_transport)


type CallTool = Callable[[str, dict[str, object]], Awaitable[dict[str, object]]]


@pytest.fixture
async def call_tool(server: FastMCP) -> AsyncGenerator[CallTool]:
    """Calls a tool through a real client and returns its structured result. A tool error
    raises `ToolError`.
    """
    async with Client(server) as client:

        async def call(name: str, arguments: dict[str, object]) -> dict[str, object]:
            result = await client.call_tool(name, arguments)
            assert isinstance(result.structured_content, dict)
            return result.structured_content

        yield call
