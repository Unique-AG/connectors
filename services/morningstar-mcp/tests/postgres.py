"""A real Postgres for the tests: a container, or the server `TEST_DB_URL` names. SQLite misses
what only Postgres does, such as refusing a NUL character, enforcing a column's length, or
locking a row two transactions update at once.
"""

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager
from contextlib import contextmanager
import os
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
import httpx2
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.community.postgres import PostgresContainer

from morningstar_mcp.persistence import AuthStoreSettings
from morningstar_mcp.persistence import DatabaseSettings
from morningstar_mcp.persistence import open_persistence
from morningstar_mcp.persistence import Persistence
from morningstar_mcp.persistence import PersistenceSettings

_SERVICE_ROOT = Path(__file__).parent.parent
_TABLES = (
    "mcp_auth_clients, mcp_auth_pending_sign_ins, mcp_auth_authorization_codes, "
    "mcp_auth_tokens, mcp_auth_credentials, mcp_auth_failed_sign_ins"
)


@contextmanager
def postgres_server() -> Generator[str]:
    """`TEST_DB_URL` names a server already running, for a machine without Docker: the tests
    only touch the database they create beside the one it names, which needs `CREATEDB`.
    Otherwise a container is started, as in CI.
    """
    provided = os.environ.get("TEST_DB_URL")
    if provided:
        yield provided
        return
    with PostgresContainer("postgres:17-alpine", driver=None) as postgres:
        yield postgres.get_connection_url()


@contextmanager
def migrated_database(server_url: str) -> Generator[str]:
    """A database of the test run's own, dropped on exit, migrated the way the chart's hook
    migrates it. Fails when the migrations differ from the tables, or do not downgrade.
    """
    name = f"morningstar_mcp_test_{uuid.uuid4().hex[:12]}"
    asyncio.run(_run_outside_a_transaction(server_url, f'CREATE DATABASE "{name}"'))
    url = str(httpx2.URL(server_url).copy_with(path=f"/{name}"))
    try:
        with _alembic(url) as config:
            command.upgrade(config, "head")
            command.check(config)
            command.downgrade(config, "base")
            command.upgrade(config, "head")
        yield url
    finally:
        asyncio.run(_run_outside_a_transaction(server_url, f'DROP DATABASE "{name}" WITH (FORCE)'))


@asynccontextmanager
async def open_postgres_persistence(database_url: str) -> AsyncGenerator[Persistence]:
    """The stores as the server opens them, on an emptied database."""
    settings = PersistenceSettings(
        database=DatabaseSettings(
            url=SecretStr(database_url),
            _env_file=None,  # pyright: ignore[reportCallIssue]
        ),
        auth=AuthStoreSettings(encryption_key=SecretStr(Fernet.generate_key().decode())),
    )
    async with open_persistence(settings) as persistence:
        async with persistence.database.begin() as session:
            await session.execute(text(f"TRUNCATE {_TABLES}"))
        yield persistence


@contextmanager
def _alembic(url: str) -> Generator[Config]:
    environment_before = os.environ.copy()
    os.environ["DB_URL"] = url
    try:
        yield Config(str(_SERVICE_ROOT / "alembic.ini"))
    finally:
        os.environ.clear()
        os.environ.update(environment_before)


async def _run_outside_a_transaction(server_url: str, statement: str) -> None:
    url = server_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url).execution_options(isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.exec_driver_sql(statement)
    finally:
        await engine.dispose()
