from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastmcp import FastMCP
from fastmcp.server.auth import StaticTokenVerifier
import httpx2
from mcp_configs import RateLimitSettings
from mcp_configs import ServerSettings
import pytest

from tests.fake_unique import FakeUnique
from tests.offline_server import build_server
from unique_workspace_mcp.mcp import http_app
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.upstream import UpstreamSettings

COMPANY = "urn:zitadel:iam:user:resourceowner:id"

type Post = Callable[..., Awaitable[str]]


@pytest.fixture
def signed_in_server(
    upstream_settings: UpstreamSettings, persistence: Persistence, unique: FakeUnique
) -> FastMCP:
    auth = StaticTokenVerifier(
        tokens={
            "anna": {"client_id": "c", "scopes": [], "sub": "user-anna", COMPANY: "company-a"},
            "ben": {"client_id": "c", "scopes": [], "sub": "user-ben", COMPANY: "company-b"},
            "no-company": {"client_id": "c", "scopes": [], "sub": "user-x"},
        }
    )
    return build_server(
        upstream_settings,
        persistence,
        httpx2.MockTransport(unique),
        auth=auth,
        rate_limit=RateLimitSettings(tool_calls_per_window=1, window_seconds=60),
    )


@asynccontextmanager
async def running(server: FastMCP, settings: ServerSettings) -> AsyncGenerator[Post]:
    """One running server that every request goes to, whoever sends it."""
    app = http_app(server, settings)
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=settings.base_url
        ) as client,
    ):

        async def send(token: str, method: str, **params: object) -> str:
            response = await client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Authorization": f"Bearer {token}",
                },
            )
            assert response.status_code == 200, response.text
            return response.text

        yield send


@pytest.mark.parametrize(
    ("method", "params"),
    [("tools/call", {"name": "list_spaces", "arguments": {}}), ("tools/list", {})],
)
async def test_acts_as_whoever_signed_in(
    signed_in_server: FastMCP,
    server_settings: ServerSettings,
    unique: FakeUnique,
    *,
    method: str,
    params: dict[str, object],
) -> None:
    async with running(signed_in_server, server_settings) as post:
        for token in ("anna", "ben"):
            _ = await post(token, method, **params)

    assert [
        (request.headers["x-company-id"], request.headers["x-user-id"])
        for request in unique.requests
    ] == [("company-a", "user-anna"), ("company-b", "user-ben")]


async def test_refuses_a_sign_in_that_names_no_company(
    signed_in_server: FastMCP, server_settings: ServerSettings, unique: FakeUnique
) -> None:
    async with running(signed_in_server, server_settings) as post:
        answer = await post("no-company", "tools/call", name="ls", arguments={})

    assert "does not name a Unique user and company" in answer
    assert unique.requests == []


async def test_counts_a_call_to_an_unknown_space_before_asking_unique(
    signed_in_server: FastMCP, server_settings: ServerSettings, unique: FakeUnique
) -> None:
    unknown: dict[str, object] = {"name": "ask_gone_12345678", "arguments": {"message": "Hello"}}
    async with running(signed_in_server, server_settings) as post:
        assert "Call list_spaces" in await post("anna", "tools/call", **unknown)
        asked = len(unique.requests)

        assert "Rate limit exceeded" in await post("anna", "tools/call", **unknown)
        assert len(unique.requests) == asked
