import asyncio
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from testcontainers.community.postgres import PostgresContainer

from backstop_mcp.config import DatabaseConfig
from backstop_mcp.db import create_engine

_SERVICE_ROOT = Path(__file__).resolve().parents[1]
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


def test_migrates_and_connects_in_chart_structured_mode(
    monkeypatch: pytest.MonkeyPatch, postgres_container: PostgresContainer
) -> None:
    postgres = postgres_container
    _psql(postgres, f"CREATE ROLE {_ROLE} LOGIN PASSWORD '{_PASSWORD}'")
    _psql(postgres, "CREATE DATABASE chart OWNER " + _ROLE)
    _set_chart_environment(monkeypatch, postgres, "chart")
    # `env.py` calls `load_dotenv()`, which must not leak into the rest of the session.
    environment = os.environ.copy()
    try:
        command.upgrade(Config(str(_SERVICE_ROOT / "alembic.ini")), "head")
    finally:
        os.environ.clear()
        os.environ.update(environment)

    async def count_revisions() -> object:
        engine = create_engine(DatabaseConfig())
        try:
            async with engine.connect() as connection:
                count: object = await connection.scalar(  # pyright: ignore[reportAny]
                    text("SELECT count(*) FROM alembic_version")
                )
                return count
        finally:
            await engine.dispose()

    assert asyncio.run(count_revisions()) == 1
