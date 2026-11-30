"""Against a real Postgres: a container, or the server `TEST_DB_URL` names."""

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import contextmanager
from datetime import datetime
from datetime import timedelta
from datetime import UTC
import os
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
import httpx2
from pydantic import SecretStr
import pytest
from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.community.postgres import PostgresContainer

from edgar_mcp.persistence import create_persistence
from edgar_mcp.persistence import database_answers
from edgar_mcp.persistence import DatabaseSettings
from edgar_mcp.persistence import open_persistence
from edgar_mcp.persistence import Persistence
from edgar_mcp.persistence import PersistenceSettings
from edgar_mcp.persistence.models import KeyValueRow

_SERVICE_ROOT = Path(__file__).parent.parent


@contextmanager
def _alembic(url: str) -> Generator[Config]:
    """The configuration the chart's hook runs `alembic` with, against `url`."""
    environment_before = os.environ.copy()
    os.environ["DB_URL"] = url
    try:
        yield Config(str(_SERVICE_ROOT / "alembic.ini"))
    finally:
        os.environ.clear()
        os.environ.update(environment_before)


@pytest.fixture(scope="session")
def server_url() -> Generator[str]:
    """The Postgres server the tests make their own databases on. `TEST_DB_URL` names one that
    is already running, for a machine without Docker: the tests never touch the database it
    names, only the ones they create and drop beside it, which needs `CREATEDB`. Otherwise a
    container is started, as in CI.
    """
    provided = os.environ.get("TEST_DB_URL")
    if provided:
        yield provided
        return
    with PostgresContainer("postgres:17-alpine", driver=None) as postgres:
        yield postgres.get_connection_url()


async def _run_outside_a_transaction(server_url: str, statement: str) -> None:
    url = server_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url).execution_options(isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.exec_driver_sql(statement)
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def database_url(server_url: str) -> Generator[str]:
    """A migrated database of the test run's own, dropped on exit. The migrations must match
    the models, or `alembic check` fails here.
    """
    name = f"edgar_mcp_test_{uuid.uuid4().hex[:12]}"
    asyncio.run(_run_outside_a_transaction(server_url, f'CREATE DATABASE "{name}"'))
    url = str(httpx2.URL(server_url).copy_with(path=f"/{name}"))
    try:
        with _alembic(url) as config:
            command.upgrade(config, "head")
            command.check(config)
        yield url
    finally:
        asyncio.run(_run_outside_a_transaction(server_url, f'DROP DATABASE "{name}" WITH (FORCE)'))


@pytest.fixture
async def persistence(database_url: str) -> AsyncGenerator[Persistence]:
    settings = DatabaseSettings(
        url=SecretStr(database_url),
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )
    persistence = create_persistence(PersistenceSettings(database=settings))
    async with open_persistence(persistence):
        async with persistence.database.begin() as session:
            await session.execute(text("TRUNCATE kv_store"))
        yield persistence


async def test_the_database_answers_the_readiness_check(persistence: Persistence) -> None:
    assert await database_answers(persistence)


async def test_the_cull_deletes_only_the_expired_sign_in_state(persistence: Persistence) -> None:
    now = datetime.now(UTC)
    async with persistence.database.begin() as session:
        await session.execute(
            insert(KeyValueRow),
            [
                {
                    "collection": "c",
                    "key": "expired",
                    "value": {},
                    "expires_at": now - timedelta(1),
                },
                {
                    "collection": "c",
                    "key": "current",
                    "value": {},
                    "expires_at": now + timedelta(1),
                },
                {"collection": "c", "key": "forever", "value": {}, "expires_at": None},
            ],
        )

    await persistence.sign_in_state.cull()

    async with persistence.database() as session:
        keys = set(await session.scalars(select(KeyValueRow.key)))
    assert keys == {"current", "forever"}
