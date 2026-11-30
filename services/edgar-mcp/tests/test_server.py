# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

from collections.abc import Iterator

from fastmcp import FastMCP
from fastmcp.server.auth import StaticTokenVerifier
from mcp_configs import ServerSettings
from pydantic import AnyHttpUrl
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.testclient import TestClient

from edgar_mcp.mcp import http_app
from edgar_mcp.mcp import run_server
from edgar_mcp.persistence import Persistence
from tests.offline_server import build_server
from tests.offline_server import fake_upstream_settings
from tests.offline_server import unanswered_upstream

MCP_HEADERS = {"Accept": "application/json, text/event-stream"}
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
LOCAL_HOST = "127.0.0.1:8000"
POD_IP_HOST = "10.1.2.3:8000"
DEPLOYED = ServerSettings(
    host="0.0.0.0",
    port=8000,
    mcp_base_url=AnyHttpUrl("https://mcp.example.com"),
    mcp_allowed_origins=[],
)


@pytest.fixture
def client(server: FastMCP, server_settings: ServerSettings) -> Iterator[TestClient]:
    with TestClient(http_app(server, server_settings)) as test_client:
        yield test_client


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The hosts `FastMCP.run` was asked to bind, without binding them."""
    hosts: list[str] = []

    def run(_: FastMCP, **options: object) -> None:
        hosts.append(str(options["host"]))

    monkeypatch.setattr(FastMCP, "run", run)
    return hosts


@pytest.mark.parametrize("path", ["/probe", "/health", "/metrics", "/ready"])
def test_ops_routes_answer_a_pod_ip_host(client: TestClient, path: str) -> None:
    assert client.get(path, headers={"Host": POD_IP_HOST}).status_code == 200


def test_mcp_route_answers_a_local_host(client: TestClient) -> None:
    headers = {**MCP_HEADERS, "Host": LOCAL_HOST}

    assert client.post("/mcp", json=PING, headers=headers).status_code == 200


def test_mcp_route_rejects_an_unknown_host(client: TestClient) -> None:
    headers = {**MCP_HEADERS, "Host": POD_IP_HOST}

    assert client.post("/mcp", json=PING, headers=headers).status_code == 421


def test_mcp_route_rejects_an_unknown_origin(client: TestClient) -> None:
    headers = {**MCP_HEADERS, "Host": LOCAL_HOST, "Origin": "https://evil.example.com"}

    assert client.post("/mcp", json=PING, headers=headers).status_code == 403


def test_cors_lets_a_browser_client_read_the_auth_and_session_headers(client: TestClient) -> None:
    headers = {**MCP_HEADERS, "Host": LOCAL_HOST, "Origin": "http://localhost:6274"}

    response = client.post("/mcp", json=PING, headers=headers)

    assert response.headers["access-control-expose-headers"] == "WWW-Authenticate, Mcp-Session-Id"


def test_cors_preflight_allows_the_mcp_request_headers(client: TestClient) -> None:
    headers = {
        "Host": LOCAL_HOST,
        "Origin": "http://localhost:6274",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "mcp-method, mcp-name, content-type",
    }

    response = client.options("/mcp", headers=headers)

    assert response.status_code == 200
    allowed = response.headers["access-control-allow-headers"].split(", ")
    assert {"Mcp-Method", "Mcp-Name"} <= set(allowed)


def test_a_server_without_auth_refuses_to_serve_beyond_loopback(
    server: FastMCP, served: list[str]
) -> None:
    with pytest.raises(RuntimeError, match="has no auth provider"):
        run_server(server, DEPLOYED)

    assert served == []


def test_a_server_without_auth_serves_on_loopback(
    server: FastMCP, server_settings: ServerSettings, served: list[str]
) -> None:
    run_server(server, server_settings)

    assert served == [server_settings.host]


def test_a_server_with_auth_serves_beyond_loopback(served: list[str]) -> None:
    run_server(FastMCP(name="Probe", auth=StaticTokenVerifier(tokens={})), DEPLOYED)

    assert served == ["0.0.0.0"]


def test_uvicorn_logs_through_the_pino_handler(
    server: FastMCP, server_settings: ServerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    uvicorn_configs: list[object] = []

    def run(_: FastMCP, **options: object) -> None:
        uvicorn_configs.append(options["uvicorn_config"])

    monkeypatch.setattr(FastMCP, "run", run)

    run_server(server, server_settings)

    assert uvicorn_configs == [{"access_log": False, "log_config": None}]


def test_ready_answers_while_the_database_does(client: TestClient) -> None:
    response = client.get("/ready", headers={"Host": POD_IP_HOST})

    assert (response.status_code, response.text) == (200, "ready")


def test_ready_refuses_while_the_database_does_not_answer(
    persistence: Persistence, server_settings: ServerSettings
) -> None:
    unreachable = create_async_engine("sqlite+aiosqlite:////nonexistent-folder/edgar.db")
    broken = persistence.model_copy(update={"database": async_sessionmaker(unreachable)})
    server = build_server(fake_upstream_settings(), broken, unanswered_upstream())
    # Without the lifespan, which would refuse to start on that database.
    client = TestClient(http_app(server, server_settings))

    response = client.get("/ready", headers={"Host": POD_IP_HOST})

    assert response.status_code == 503
