"""Tests for the consolidated kb_mcp Settings module."""

import secrets

import azure.identity
import pytest
from azure.core.credentials import AccessToken
from pydantic import ValidationError

from kb_mcp.settings import DEFAULT_MCP_TOOLS, Settings, get_settings

pytestmark = pytest.mark.ai


def test_frontend_base_url_str_none_when_unset(monkeypatch):
    monkeypatch.delenv("UNIQUE_MCP_FRONTEND_BASE_URL", raising=False)
    get_settings.cache_clear()
    assert get_settings().frontend_base_url_str() is None


def test_frontend_base_url_str_strips_trailing_slash(monkeypatch):
    monkeypatch.setenv("UNIQUE_MCP_FRONTEND_BASE_URL", "https://example.unique.app/")
    get_settings.cache_clear()
    assert get_settings().frontend_base_url_str() == "https://example.unique.app"


def test_get_settings_is_cached(monkeypatch):
    assert get_settings() is get_settings()


def test_storage_must_be_durable_without_ephemeral_opt_in(monkeypatch):
    monkeypatch.delenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    with pytest.raises(ValidationError, match="OAuth storage is not durable"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_storage_allowed_when_ephemeral_opt_in_set(monkeypatch):
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "true")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.allow_ephemeral_oauth_storage is True


def test_storage_allowed_with_database_url_and_encryption_key(monkeypatch):
    monkeypatch.delenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/kb_mcp")
    monkeypatch.setenv("ENCRYPTION_KEY", secrets.token_hex(32))
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.database_url is not None


class _FakeEntra:
    def get_token(self, *_scopes: str) -> AccessToken:
        return AccessToken("dummy-token", 0)


@pytest.fixture
def workload_identity(monkeypatch):
    monkeypatch.delenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("ENCRYPTION_KEY", secrets.token_hex(32))
    for name, value in {
        "DATABASE_AUTH_MODE": "workload_identity",
        "POSTGRESQL_HOST": "db.example.com",
        "POSTGRESQL_DATABASE": "kb-mcp",
        "POSTGRESQL_USERNAME": "id-kb-mcp",
        "POSTGRESQL_SSL_MODE": "verify-full",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(azure.identity, "WorkloadIdentityCredential", _FakeEntra)


async def test_workload_identity_logs_in_with_an_entra_token(workload_identity):
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.database_dsn == "postgresql://id-kb-mcp@db.example.com:5432/kb-mcp"
    assert await settings.database_connect_args["password"]() == "dummy-token"
    assert settings.database_connect_args["ssl"].check_hostname


def test_workload_identity_refuses_a_password_url_beside_it(
    workload_identity, monkeypatch
):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/kb_mcp")
    with pytest.raises(ValidationError, match="takes no DB_URL"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_workload_identity_needs_the_encryption_key(workload_identity, monkeypatch):
    monkeypatch.delenv("ENCRYPTION_KEY")
    with pytest.raises(ValidationError, match="DATABASE_AUTH_MODE=workload_identity"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_storage_rejects_encryption_key_that_is_not_valid_hex(monkeypatch):
    monkeypatch.delenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/kb_mcp")
    monkeypatch.setenv("ENCRYPTION_KEY", "z" * 64)  # right length, not hex
    with pytest.raises(ValidationError, match="not valid hex"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_storage_rejects_encryption_key_with_wrong_length(monkeypatch):
    monkeypatch.delenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/kb_mcp")
    monkeypatch.setenv("ENCRYPTION_KEY", secrets.token_hex(16))  # 32 hex chars, not 64
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_storage_rejects_database_url_without_encryption_key(monkeypatch):
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/kb_mcp")
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    with pytest.raises(ValidationError, match="half-configured"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_storage_rejects_ephemeral_flag_with_durable_pair(monkeypatch):
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/kb_mcp")
    monkeypatch.setenv("ENCRYPTION_KEY", "a" * 64)
    with pytest.raises(ValidationError, match="Refuse ALLOW_EPHEMERAL"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_content_tree_timeout_defaults_and_env_override(monkeypatch):
    get_settings.cache_clear()
    assert get_settings().walk_timeout_seconds == 30.0
    assert get_settings().walk_max_timeout_seconds == 45.0

    monkeypatch.setenv("KB_MCP_WALK_TIMEOUT_SECONDS", "20")
    monkeypatch.setenv("KB_MCP_WALK_MAX_TIMEOUT_SECONDS", "25")
    get_settings.cache_clear()
    assert get_settings().walk_timeout_seconds == 20.0
    assert get_settings().walk_max_timeout_seconds == 25.0


def test_content_tree_timeout_rejects_default_above_max(monkeypatch):
    monkeypatch.setenv("KB_MCP_WALK_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("KB_MCP_WALK_MAX_TIMEOUT_SECONDS", "20")
    get_settings.cache_clear()

    with pytest.raises(ValidationError, match="must not exceed"):
        get_settings()


def test_enabled_tools_defaults_to_all_but_upload_file(monkeypatch):
    monkeypatch.delenv("KB_MCP_ENABLED_TOOLS", raising=False)
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.enabled_tools == DEFAULT_MCP_TOOLS
    assert settings.disabled_tool_names() == {"upload_file"}


def test_enabled_tools_empty_string_uses_the_default(monkeypatch):
    monkeypatch.setenv("KB_MCP_ENABLED_TOOLS", "")
    get_settings.cache_clear()
    assert get_settings().enabled_tools == DEFAULT_MCP_TOOLS


def test_enabled_tools_parses_comma_list(monkeypatch):
    monkeypatch.setenv("KB_MCP_ENABLED_TOOLS", "search, read_file")
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.enabled_tools == frozenset({"search", "read_file"})
    assert settings.disabled_tool_names() == frozenset(
        {"content_tree", "content_metadata", "upload_file"}
    )


def test_enabled_tools_rejects_unknown_name(monkeypatch):
    monkeypatch.setenv("KB_MCP_ENABLED_TOOLS", "search,nope")
    get_settings.cache_clear()
    with pytest.raises(ValidationError, match="Unknown tool"):
        get_settings()


def test_enabled_tools_rejects_empty_list(monkeypatch):
    monkeypatch.setenv("KB_MCP_ENABLED_TOOLS", "  ,  ")
    get_settings.cache_clear()
    with pytest.raises(ValidationError, match="empty"):
        get_settings()


def test_scope_lookup_concurrency_env_override(monkeypatch):
    monkeypatch.setenv("KB_MCP_SEARCH_SCOPE_LOOKUP_CONCURRENCY", "3")
    get_settings.cache_clear()
    assert get_settings().scope_lookup_concurrency == 3


def test_clamped_walk_timeout_uses_default_then_ceiling():
    settings = Settings()
    assert settings.clamped_walk_timeout(None) == 30.0
    assert settings.clamped_walk_timeout(12.0) == 12.0
    assert settings.clamped_walk_timeout(300.0) == 45.0
    assert settings.clamped_walk_timeout(-1.0) == 0.0


def test_clamped_walk_timeout_follows_configured_values(monkeypatch):
    monkeypatch.setenv("KB_MCP_WALK_TIMEOUT_SECONDS", "20")
    monkeypatch.setenv("KB_MCP_WALK_MAX_TIMEOUT_SECONDS", "25")
    settings = Settings()
    assert settings.clamped_walk_timeout(None) == 20.0
    assert settings.clamped_walk_timeout(40.0) == 25.0


def test_walk_env_names_apply(monkeypatch):
    monkeypatch.setenv("KB_MCP_WALK_TIMEOUT_SECONDS", "11")
    monkeypatch.setenv("KB_MCP_TREE_CACHE_MAX_ENTRIES", "7")
    settings = Settings()
    assert settings.walk_timeout_seconds == 11.0
    assert settings.tree_cache_max_entries == 7


def test_upload_file_needs_the_stream_url(monkeypatch):
    monkeypatch.setenv("KB_MCP_ENABLED_TOOLS", "upload_file")
    monkeypatch.delenv("KB_MCP_FILE_STREAM_URL", raising=False)

    with pytest.raises(ValueError, match="KB_MCP_FILE_STREAM_URL"):
        get_settings()
