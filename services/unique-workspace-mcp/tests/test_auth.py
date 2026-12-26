# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

from typing import override

from fastmcp import FastMCP
import httpx2
from key_value.aio.stores.memory import MemoryStore
from key_value.aio.stores.postgresql import PostgreSQLStore
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings
from pydantic import AnyHttpUrl
from pydantic import SecretStr
import pytest

from tests.offline_server import build_server
from unique_workspace_mcp.mcp import AuthMode
from unique_workspace_mcp.mcp import AuthSettings
from unique_workspace_mcp.mcp import create_auth
from unique_workspace_mcp.mcp import http_app
from unique_workspace_mcp.mcp import run_server
from unique_workspace_mcp.persistence import DatabaseSettings
from unique_workspace_mcp.persistence import open_persistence
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.persistence import PersistenceSettings
from unique_workspace_mcp.upstream import UpstreamSettings

ISSUER = "https://zitadel.example.com"
DEPLOYED = ServerSettings(
    host="0.0.0.0",
    port=8000,
    mcp_base_url=AnyHttpUrl("https://mcp.example.com"),
    mcp_allowed_origins=[],
)


@pytest.fixture(autouse=True)
def zitadel_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    """Answers the proxy's OpenID discovery without a network."""

    def get(url: str, **_: object) -> httpx2.Response:
        configuration = {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/oauth/v2/authorize",
            "token_endpoint": f"{ISSUER}/oauth/v2/token",
            "jwks_uri": f"{ISSUER}/oauth/v2/keys",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
        }
        return httpx2.Response(200, json=configuration, request=httpx2.Request("GET", url))

    monkeypatch.setattr(httpx2, "get", get)


def zitadel() -> ZitadelSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see."""
    return ZitadelSettings(
        base_url=AnyHttpUrl(ISSUER),
        client_id="unique-workspace-mcp",
        client_secret=None,
        jwt_signing_key=SecretStr("k" * 32),
        org_id=None,
    )


def test_users_sign_in_with_the_zitadel_identity_scopes(server_settings: ServerSettings) -> None:
    auth = create_auth(zitadel=zitadel(), server=server_settings, store=MemoryStore())

    assert auth is not None
    assert auth.required_scopes == ["openid", "profile", "urn:zitadel:iam:user:resourceowner"]


async def test_a_call_without_a_token_is_refused(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.MockTransport,
    server_settings: ServerSettings,
) -> None:
    auth = create_auth(zitadel=zitadel(), server=server_settings, store=MemoryStore())
    app = http_app(
        build_server(upstream_settings, persistence, upstream_transport, auth=auth), server_settings
    )

    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=server_settings.base_url
        ) as client,
    ):
        response = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Accept": "application/json, text/event-stream"},
        )

    assert response.status_code == 401


def test_a_server_that_signs_users_in_serves_beyond_loopback(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.MockTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hosts: list[str] = []

    def run(_: FastMCP, **options: object) -> None:
        hosts.append(str(options["host"]))

    monkeypatch.setattr(FastMCP, "run", run)
    auth = create_auth(zitadel=zitadel(), server=DEPLOYED, store=MemoryStore())

    run_server(
        build_server(upstream_settings, persistence, upstream_transport, auth=auth), DEPLOYED
    )

    assert hosts == ["0.0.0.0"]


def test_a_deployment_that_sets_no_mode_signs_users_in() -> None:
    assert AuthSettings.model_construct().mode is AuthMode.ZITADEL


def test_without_zitadel_no_one_signs_in_and_the_server_stays_on_loopback(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.MockTransport,
    server_settings: ServerSettings,
) -> None:
    auth = create_auth(zitadel=None, server=server_settings, store=None)

    assert auth is None
    with pytest.raises(RuntimeError, match="has no auth provider"):
        run_server(
            build_server(upstream_settings, persistence, upstream_transport, auth=auth), DEPLOYED
        )


class _RecordingStore(PostgreSQLStore):
    closed: bool = False

    @override
    async def close(self) -> None:
        self.closed = True


async def test_the_sign_in_store_is_closed_when_the_server_stops() -> None:
    sign_in = _RecordingStore(url="postgresql://user:secret@localhost:5432/unique_workspace_mcp")
    settings = PersistenceSettings(
        database=DatabaseSettings(
            url=SecretStr("postgresql://user:secret@localhost:5432/unique_workspace_mcp")
        )
    )

    async with open_persistence(settings, sign_in):
        assert not sign_in.closed

    assert sign_in.closed
