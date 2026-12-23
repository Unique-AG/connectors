from collections.abc import Generator

import pytest
from testcontainers.community.postgres import PostgresContainer

from space_config_mcp.mcp.auth.settings import AuthSettings
from space_config_mcp.mcp.auth.storage import build_storage

_ROLE = "chart_user"
_PASSWORD = "p#a?s/s@w:o%rd"


@pytest.fixture(scope="module")
def postgres() -> Generator[PostgresContainer]:
    with PostgresContainer("postgres:17-alpine") as postgres:
        _psql(postgres, f"CREATE ROLE {_ROLE} LOGIN PASSWORD '{_PASSWORD}'")
        _psql(postgres, "CREATE DATABASE chart OWNER " + _ROLE)
        yield postgres


def _set_chart_environment(
    monkeypatch: pytest.MonkeyPatch, postgres: PostgresContainer, database: str
) -> None:
    """What the base chart injects in structured mode: the raw parts and the URL made of them."""
    parts = {
        "HOST": postgres.get_container_host_ip(),
        "PORT": str(postgres.get_exposed_port(5432)),
        "DATABASE": database,
        "USERNAME": _ROLE,
        "PASSWORD": _PASSWORD,
        "SSL_MODE": "disable",
    }
    for key, value in parts.items():
        monkeypatch.setenv(f"POSTGRESQL_{key}", value)
    monkeypatch.delenv("DB_URL", raising=False)
    url = "postgresql://{USERNAME}:{PASSWORD}@{HOST}:{PORT}/{DATABASE}?sslmode={SSL_MODE}"
    monkeypatch.setenv("DATABASE_URL", url.format_map(parts))


def _psql(postgres: PostgresContainer, sql: str) -> None:
    code, output = postgres.exec(
        ["psql", "-U", postgres.username, "-d", postgres.dbname, "-v", "ON_ERROR_STOP=1", "-c", sql]
    )
    assert code == 0, output


async def test_oauth_storage_connects_in_chart_structured_mode(
    monkeypatch: pytest.MonkeyPatch, postgres: PostgresContainer
) -> None:
    _set_chart_environment(monkeypatch, postgres, "chart")
    monkeypatch.setenv("ENCRYPTION_KEY", "ab" * 32)
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "false")
    monkeypatch.setenv("UNIQUE_MCP_PUBLIC_BASE_URL", "https://space.example")
    monkeypatch.setenv("ZITADEL_BASE_URL", "https://id.example")
    monkeypatch.setenv("ZITADEL_CLIENT_ID", "client")
    monkeypatch.setenv("ZITADEL_JWT_SIGNING_KEY", "kkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkk")

    storage = build_storage(AuthSettings())  # pyright: ignore[reportCallIssue]
    await storage.put("key", {"value": "stored"}, collection="chart")

    assert await storage.get("key", collection="chart") == {"value": "stored"}
