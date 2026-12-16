from typing import Any

import httpx2
import pytest
from fastmcp.server.auth.oidc_proxy import OIDCProxy
from mcp_auth import zitadel
from pydantic import SecretStr

from tiingo_mcp.auth import create_auth
from tiingo_mcp.settings import Settings

ISSUER = "https://issuer.example.com"
OIDC_CONFIG = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/oauth/v2/authorize",
    "token_endpoint": f"{ISSUER}/oauth/v2/token",
    "jwks_uri": f"{ISSUER}/oauth/v2/keys",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
}


@pytest.fixture(autouse=True)
def zitadel_discovery(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    requested: list[str] = []

    def get(url: str, **_: Any) -> httpx2.Response:  # noqa: ANN401
        requested.append(url)
        return httpx2.Response(200, json=OIDC_CONFIG, request=httpx2.Request("GET", url))

    monkeypatch.setattr(httpx2, "get", get)
    return requested


@pytest.fixture
def proxy_kwargs(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The keyword arguments the OIDCProxy is constructed with."""
    received: dict[str, Any] = {}

    class RecordingProxy(OIDCProxy):
        def __init__(self, **kwargs: Any) -> None:  # noqa: ANN401
            received.update(kwargs)
            super().__init__(**kwargs)

    monkeypatch.setattr(zitadel, "ZitadelOIDCProxy", RecordingProxy)
    return received


def zitadel_settings(**overrides: Any) -> Settings:  # noqa: ANN401
    return Settings(
        _env_file=None,
        tiingo_api_key=SecretStr("k"),
        mcp_auth_mode="zitadel",
        zitadel_issuer_url=ISSUER,
        zitadel_client_id="client",
        mcp_jwt_signing_key="k" * 32,
        **overrides,
    )


def test_no_auth_in_none_mode() -> None:
    settings = Settings(_env_file=None, tiingo_api_key=SecretStr("k"), mcp_auth_mode="none")
    assert create_auth(settings) is None


def test_zitadel_proxy_discovers_the_issuer(zitadel_discovery: list[str]) -> None:
    auth = create_auth(zitadel_settings())
    assert auth is not None
    assert zitadel_discovery == [f"{ISSUER}/.well-known/openid-configuration"]
    assert auth.required_scopes == ["openid", "profile", "urn:zitadel:iam:user:resourceowner"]


def test_zitadel_proxy_is_a_public_client_even_if_a_secret_is_in_the_environment(
    monkeypatch: pytest.MonkeyPatch, proxy_kwargs: dict[str, Any]
) -> None:
    monkeypatch.setenv("ZITADEL_CLIENT_SECRET", "from-the-environment")
    create_auth(zitadel_settings())
    assert proxy_kwargs["client_secret"] is None
    assert proxy_kwargs["token_endpoint_auth_method"] == "none"


def test_org_scope_is_requested_but_not_required_or_registrable(
    proxy_kwargs: dict[str, Any],
) -> None:
    auth = create_auth(zitadel_settings(zitadel_org_id="42"))
    assert auth is not None
    org_scope = "urn:zitadel:iam:org:id:42"
    assert org_scope in proxy_kwargs["extra_authorize_params"]["scope"].split()
    assert org_scope not in auth.required_scopes
    registration = auth.client_registration_options
    assert registration is not None
    assert org_scope not in (registration.valid_scopes or [])


def test_refresh_token_is_requested_but_not_required(proxy_kwargs: dict[str, Any]) -> None:
    auth = create_auth(zitadel_settings())
    assert auth is not None
    registration = auth.client_registration_options
    assert registration is not None
    assert registration.valid_scopes is not None
    assert "offline_access" in proxy_kwargs["extra_authorize_params"]["scope"].split()
    assert "offline_access" in registration.valid_scopes
    assert "offline_access" not in auth.required_scopes
