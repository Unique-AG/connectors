# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import cast

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.transports import FastMCPTransport
from fastmcp.server.auth import AccessToken
from fastmcp.server.dependencies import get_access_token
import httpx2
from mcp_configs import ServerSettings
from pydantic import AnyHttpUrl
import pytest

from tests.fake_unique import FakeUnique
from tests.offline_server import build_server
from tests.offline_server import fake_upstream_settings
from tests.offline_server import open_fake_persistence
from tests.offline_server import SIGNED_IN
from unique_workspace_mcp.mcp import dependencies
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.upstream import UpstreamSettings

type Json = dict[str, object]
type CallTool = Callable[..., Awaitable[Json]]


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
def unique() -> FakeUnique:
    return FakeUnique()


@pytest.fixture
def upstream_transport(unique: FakeUnique) -> httpx2.MockTransport:
    return httpx2.MockTransport(unique)


@pytest.fixture
async def persistence() -> AsyncGenerator[Persistence]:
    async with open_fake_persistence() as fake:
        yield fake


@pytest.fixture(autouse=True)
def signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server built without sign-in has no token, so its calls are made as `SIGNED_IN`."""
    token = AccessToken(
        token="dummy-token",
        client_id="dummy-client",
        scopes=[],
        claims={
            "sub": SIGNED_IN.user_id,
            "urn:zitadel:iam:user:resourceowner:id": SIGNED_IN.company_id,
        },
    )
    monkeypatch.setattr(dependencies, "get_access_token", lambda: get_access_token() or token)


@pytest.fixture
def server(
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.MockTransport,
) -> FastMCP:
    return build_server(upstream_settings, persistence, upstream_transport)


@pytest.fixture
async def client(server: FastMCP) -> AsyncGenerator[Client[FastMCPTransport]]:
    async with Client(server) as connected:
        yield connected


@pytest.fixture
def call_tool(client: Client[FastMCPTransport]) -> CallTool:
    async def call(name: str, /, **arguments: object) -> Json:
        result = await client.call_tool(name, arguments)
        return cast(Json, result.structured_content)

    return call
