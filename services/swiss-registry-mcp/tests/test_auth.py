# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T10:07:08+00:00

from fastmcp import FastMCP
import httpx2
from key_value.aio.stores.memory import MemoryStore
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings
from pydantic import AnyHttpUrl
from pydantic import SecretStr
import pytest

from swiss_registry_mcp.mcp import AuthMode
from swiss_registry_mcp.mcp import AuthSettings
from swiss_registry_mcp.mcp import create_auth
from swiss_registry_mcp.mcp import http_app
from swiss_registry_mcp.mcp import run_server
from tests.offline_server import build_server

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
        client_id="swiss-registry-mcp",
        client_secret=None,
        jwt_signing_key=SecretStr("k" * 32),
        org_id=None,
    )


def test_users_sign_in_with_the_zitadel_identity_scopes(server_settings: ServerSettings) -> None:
    auth = create_auth(zitadel=zitadel(), server=server_settings, store=MemoryStore())

    assert auth is not None
    assert auth.required_scopes == ["openid", "profile", "urn:zitadel:iam:user:resourceowner"]


async def test_a_call_without_a_token_is_refused(*, server_settings: ServerSettings) -> None:
    auth = create_auth(zitadel=zitadel(), server=server_settings, store=MemoryStore())
    app = http_app(build_server(auth=auth), server_settings)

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
    *, monkeypatch: pytest.MonkeyPatch
) -> None:
    hosts: list[str] = []

    def run(_: FastMCP, **options: object) -> None:
        hosts.append(str(options["host"]))

    monkeypatch.setattr(FastMCP, "run", run)
    auth = create_auth(zitadel=zitadel(), server=DEPLOYED, store=MemoryStore())

    run_server(build_server(auth=auth), DEPLOYED)

    assert hosts == ["0.0.0.0"]


def test_a_deployment_that_sets_no_mode_signs_users_in() -> None:
    assert AuthSettings.model_construct().mode is AuthMode.ZITADEL


def test_without_zitadel_no_one_signs_in_and_the_server_stays_on_loopback(
    *, server_settings: ServerSettings
) -> None:
    auth = create_auth(zitadel=None, server=server_settings, store=None)

    assert auth is None
    with pytest.raises(RuntimeError, match="has no auth provider"):
        run_server(build_server(auth=auth), DEPLOYED)
