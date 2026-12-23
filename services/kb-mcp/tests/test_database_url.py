from collections.abc import Generator

import pytest
from testcontainers.community.postgres import PostgresContainer

from kb_mcp.auth.storage import build_storage
from kb_mcp.settings import Settings

_ROLE = "chart_user"
_PASSWORD = "p#a?s/s@w:o%rd"


@pytest.fixture(scope="module")
def postgres() -> Generator[PostgresContainer]:
    with PostgresContainer(
        "postgres:17-alpine", username=_ROLE, password=_PASSWORD, dbname="chart"
    ) as postgres:
        yield postgres


def _set_chart_environment(
    monkeypatch: pytest.MonkeyPatch, postgres: PostgresContainer
) -> None:
    """What the base chart injects in structured mode: the raw parts and the URL made of them."""
    parts = {
        "HOST": postgres.get_container_host_ip(),
        "PORT": str(postgres.get_exposed_port(5432)),
        "DATABASE": "chart",
        "USERNAME": _ROLE,
        "PASSWORD": _PASSWORD,
        "SSL_MODE": "disable",
    }
    for key, value in parts.items():
        monkeypatch.setenv(f"POSTGRESQL_{key}", value)
    monkeypatch.delenv("DB_URL", raising=False)
    url = (
        "postgresql://{USERNAME}:{PASSWORD}@{HOST}:{PORT}/{DATABASE}?sslmode={SSL_MODE}"
    )
    monkeypatch.setenv("DATABASE_URL", url.format_map(parts))


def test_a_bad_url_keeps_the_password_out_of_the_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE", "chart")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:hunter2@db:nope/app")

    with pytest.raises(ValueError, match="not a valid PostgreSQL") as error:
        _ = Settings()

    assert "hunter2" not in str(error.value)


async def test_oauth_storage_connects_in_chart_structured_mode(
    monkeypatch: pytest.MonkeyPatch, postgres: PostgresContainer
) -> None:
    _set_chart_environment(monkeypatch, postgres)
    monkeypatch.setenv("ENCRYPTION_KEY", "ab" * 32)
    monkeypatch.setenv("DATABASE", "chart")  # unrelated, but it is the field's name
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "false")

    storage = build_storage(Settings())
    await storage.put("key", {"value": "stored"}, collection="chart")

    assert await storage.get("key", collection="chart") == {"value": "stored"}
