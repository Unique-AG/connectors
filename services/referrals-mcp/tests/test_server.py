# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from collections.abc import Iterator

from fastmcp import FastMCP
from fastmcp.server.auth import StaticTokenVerifier
from mcp_configs import ServerSettings
from pydantic import AnyHttpUrl
import pytest
from starlette.testclient import TestClient

from referrals_mcp import main as referrals_main
from referrals_mcp.contexts import JobSettings
from referrals_mcp.main import _check_keep_chats
from referrals_mcp.mcp import http_app
from referrals_mcp.mcp import run_server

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


@pytest.mark.parametrize("path", ["/probe", "/health", "/metrics"])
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


def test_refuses_to_keep_chats_beyond_loopback() -> None:
    keeping = JobSettings(keep_chats=True, _env_file=None)  # pyright: ignore[reportCallIssue]

    with pytest.raises(RuntimeError, match=r"^JOBS_KEEP_CHATS keeps every space chat in Unique"):
        _check_keep_chats(DEPLOYED, keeping)


def test_keeps_chats_on_loopback(server_settings: ServerSettings) -> None:
    keeping = JobSettings(keep_chats=True, _env_file=None)  # pyright: ignore[reportCallIssue]

    _check_keep_chats(server_settings, keeping)


def test_keeps_chats_on_loopback_behind_a_tunnel(server_settings: ServerSettings) -> None:
    keeping = JobSettings(keep_chats=True, _env_file=None)  # pyright: ignore[reportCallIssue]
    tunnelled = server_settings.model_copy(
        update={"mcp_base_url": AnyHttpUrl("https://tunnel.example.com")}
    )

    _check_keep_chats(tunnelled, keeping)


def test_deletes_chats_beyond_loopback_by_default() -> None:
    jobs = JobSettings(_env_file=None)  # pyright: ignore[reportCallIssue]

    _check_keep_chats(DEPLOYED, jobs)


def test_does_not_start_keeping_chats_beyond_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("MCP_BASE_URL", "https://mcp.example.com")
    monkeypatch.setenv("JOBS_KEEP_CHATS", "true")
    monkeypatch.setattr(referrals_main, "run_server", served_anyway)

    with pytest.raises(RuntimeError, match=r"^JOBS_KEEP_CHATS keeps every space chat in Unique"):
        referrals_main.main()


def served_anyway(*_: object) -> None:
    pytest.fail("The server started with JOBS_KEEP_CHATS beyond loopback")
