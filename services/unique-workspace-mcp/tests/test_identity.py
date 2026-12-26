from fastmcp import FastMCP
from fastmcp.server.auth import StaticTokenVerifier
import httpx2
from mcp_configs import ServerSettings
import pytest

from tests.fake_unique import FakeUnique
from tests.offline_server import build_server
from unique_workspace_mcp.mcp import http_app
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.upstream import UpstreamSettings

COMPANY = "urn:zitadel:iam:user:resourceowner:id"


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
    return build_server(upstream_settings, persistence, httpx2.MockTransport(unique), auth=auth)


async def call(server: FastMCP, settings: ServerSettings, *, token: str, method: str) -> str:
    app = http_app(server, settings)
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=settings.base_url
        ) as client,
    ):
        params: dict[str, object] = (
            {"name": "ls", "arguments": {}} if method == "tools/call" else {}
        )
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


@pytest.mark.parametrize("method", ["tools/call", "tools/list"])
async def test_acts_as_whoever_signed_in(
    signed_in_server: FastMCP, server_settings: ServerSettings, unique: FakeUnique, *, method: str
) -> None:
    for token in ("anna", "ben"):
        _ = await call(signed_in_server, server_settings, token=token, method=method)

    assert [
        (request.headers["x-company-id"], request.headers["x-user-id"])
        for request in unique.requests
    ] == [("company-a", "user-anna"), ("company-b", "user-ben")]


async def test_refuses_a_sign_in_that_names_no_company(
    signed_in_server: FastMCP, server_settings: ServerSettings, unique: FakeUnique
) -> None:
    answer = await call(signed_in_server, server_settings, token="no-company", method="tools/call")

    assert "does not name a Unique user and company" in answer
    assert unique.requests == []
