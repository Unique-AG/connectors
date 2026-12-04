"""Tests for OAuth wiring — the P0: client_storage must never be None.

FastMCP's OAuthProxy falls back to an on-disk store under
``settings.home / "oauth-proxy"`` whenever ``client_storage`` is ``None``.
That fallback directory does not exist in the deployed container (no ``$HOME``,
read-only root filesystem) and, even where it does exist, is per-pod and does
not survive a rollout or a second replica. These tests assert kb-mcp never
lets that fallback trigger.
"""

import secrets
from unittest.mock import MagicMock, patch

import httpx2
import pytest
from fastmcp.server.auth.oidc_proxy import OIDCProxy

from kb_mcp.auth import build_auth
from kb_mcp.auth.storage import build_storage
from kb_mcp.settings import get_settings

pytestmark = pytest.mark.ai

_SIGNING_KEY = "test-jwt-signing-key-0123456789abcdef"


@pytest.fixture
def zitadel_discovery(monkeypatch):
    """Answers the proxy's OIDC discovery request without a network."""

    def get(url: str, **_: object) -> httpx2.Response:
        issuer = url.removesuffix("/.well-known/openid-configuration")
        configuration = {
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/oauth/v2/authorize",
            "token_endpoint": f"{issuer}/oauth/v2/token",
            "jwks_uri": f"{issuer}/oauth/v2/keys",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
        }
        return httpx2.Response(
            200, json=configuration, request=httpx2.Request("GET", url)
        )

    monkeypatch.setattr(httpx2, "get", get)


@pytest.fixture
def durable_settings(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/kb_mcp")
    monkeypatch.setenv("ENCRYPTION_KEY", secrets.token_hex(32))
    # .env.test defaults this to true; override it for the durable case.
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "false")
    get_settings.cache_clear()
    settings = get_settings()
    get_settings.cache_clear()
    return settings


@pytest.fixture
def ephemeral_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "true")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    get_settings.cache_clear()
    settings = get_settings()
    get_settings.cache_clear()
    return settings


def test_build_storage_with_database_url_returns_a_store(durable_settings):
    assert build_storage(durable_settings) is not None


def test_build_storage_ephemeral_opt_in_returns_a_store(ephemeral_settings):
    assert build_storage(ephemeral_settings) is not None


def test_build_auth_never_passes_none_client_storage(durable_settings):
    with patch("kb_mcp.auth.oidc_proxy.create_zitadel_oidc_proxy") as mock_create:
        mock_create.return_value = MagicMock()
        build_auth(durable_settings)

    _, kwargs = mock_create.call_args
    assert kwargs["client_storage"] is not None


def test_build_auth_uses_a_secretless_zitadel_client(durable_settings, monkeypatch):
    monkeypatch.setenv("ZITADEL_CLIENT_SECRET", "legacy-secret")
    with patch("kb_mcp.auth.oidc_proxy.create_zitadel_oidc_proxy") as mock_create:
        mock_create.return_value = MagicMock()
        build_auth(durable_settings)

    _, kwargs = mock_create.call_args
    zitadel = kwargs["zitadel"]
    assert zitadel.client_secret is None
    assert zitadel.org_id is None
    assert zitadel.client_id == "test-client-id"
    assert zitadel.issuer == "https://id.test.unique.app"
    # Local secret for FastMCP's own downstream JWTs, never sent to Zitadel —
    # required because OIDCProxy raises without either client_secret or this.
    assert zitadel.jwt_signing_key.get_secret_value() == _SIGNING_KEY
    assert kwargs["base_url"] == durable_settings.base_url.encoded_string()


def test_build_auth_passes_no_salt_since_the_storage_encrypts_itself(durable_settings):
    with patch("kb_mcp.auth.oidc_proxy.create_zitadel_oidc_proxy") as mock_create:
        mock_create.return_value = MagicMock()
        build_auth(durable_settings)

    _, kwargs = mock_create.call_args
    assert kwargs.get("encryption_salt") is None


@pytest.mark.usefixtures("zitadel_discovery")
def test_build_auth_builds_a_zitadel_proxy(durable_settings):
    assert isinstance(build_auth(durable_settings), OIDCProxy)


def test_build_storage_treats_decryption_errors_as_misses(durable_settings):
    store = build_storage(durable_settings)
    assert store.raise_on_decryption_error is False


async def test_build_auth_passes_the_ephemeral_dev_store_in_ephemeral_dev_mode(
    ephemeral_settings, tmp_path
):
    with patch("kb_mcp.auth.oidc_proxy.create_zitadel_oidc_proxy") as mock_create:
        mock_create.return_value = MagicMock()
        build_auth(ephemeral_settings)

    _, kwargs = mock_create.call_args
    storage = kwargs["client_storage"]
    await storage.put("client-1", {"token": "plain-token"}, collection="clients")

    assert await storage.get("client-1", collection="clients") == {
        "token": "plain-token"
    }
    written = [
        path for path in (tmp_path / "kb-mcp-oauth-dev").rglob("*") if path.is_file()
    ]
    assert written
    assert not any("plain-token" in path.read_text() for path in written)


def test_missing_database_url_raises_instead_of_falling_back(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    # .env.test defaults this to true; override it to hit the "not durable" branch.
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "false")
    get_settings.cache_clear()
    with pytest.raises(Exception, match="OAuth storage is not durable"):
        get_settings()
    get_settings.cache_clear()


def test_a_signing_key_under_32_characters_is_refused(monkeypatch):
    monkeypatch.setenv("ZITADEL_JWT_SIGNING_KEY", "k" * 31)
    get_settings.cache_clear()
    with pytest.raises(Exception, match="ZITADEL_JWT_SIGNING_KEY"):
        get_settings()
    get_settings.cache_clear()
