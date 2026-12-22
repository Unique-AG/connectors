# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T10:07:08+00:00

from collections.abc import AsyncGenerator, Awaitable, Callable

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.client import CallToolResult
import httpx2
from mcp_configs import ServerSettings
from pydantic import AnyHttpUrl
import pytest

from swiss_registry_mcp.persistence import Persistence
from swiss_registry_mcp.upstream import UpstreamSettings
from tests.offline_server import build_server
from tests.offline_server import fake_upstream
from tests.offline_server import fake_upstream_settings
from tests.offline_server import open_fake_persistence

type CallTool = Callable[[str, dict[str, object]], Awaitable[CallToolResult]]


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
def upstream_transport() -> httpx2.MockTransport:
    """Stands in for Zefix and SHAB."""
    return httpx2.MockTransport(fake_upstream)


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
    return build_server(upstream_settings, upstream_transport, persistence=persistence)


@pytest.fixture
def call_tool(server: FastMCP) -> CallTool:
    """Calls a tool through a real FastMCP client, as the platform does."""

    async def call(name: str, arguments: dict[str, object]) -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(name, arguments, raise_on_error=False)

    return call
