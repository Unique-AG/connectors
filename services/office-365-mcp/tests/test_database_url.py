import pytest
from testcontainers.community.postgres import PostgresContainer

from office_365_mcp.auth import build_oauth_storage
from office_365_mcp.config import DatabaseConfig, EntraConfig

_ROLE = "chart_user"
_PASSWORD = "p#a?s/s@w:o%rd"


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
    monkeypatch: pytest.MonkeyPatch, postgres_container: PostgresContainer
) -> None:
    postgres = postgres_container
    _psql(postgres, f"CREATE ROLE {_ROLE} LOGIN PASSWORD '{_PASSWORD}'")
    _psql(postgres, "CREATE DATABASE chart OWNER " + _ROLE)
    _set_chart_environment(monkeypatch, postgres, "chart")
    entra = EntraConfig.model_validate(
        {
            "tenant_id": "8a9c3c47-0f9e-4a24-9b1e-2f0d5c6b7a81",
            "client_id": "1f2e3d4c-5b6a-7988-9a0b-1c2d3e4f5061",
            "client_secret": "entra-client-secret-value",
        }
    )

    storage = build_oauth_storage(entra, DatabaseConfig())
    await storage.put("key", {"value": "stored"}, collection="chart")

    assert await storage.get("key", collection="chart") == {"value": "stored"}
