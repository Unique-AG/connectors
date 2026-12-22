from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from backstop_mcp.credential_auth import AuthBase

# These tests create and drop the auth tables around each test. The rest of the suite shares the
# migrated database in the same container, so they get a database of their own.
_DATABASE = "credential_auth"


@pytest.fixture(scope="session")
def credential_auth_url(postgres_container: PostgresContainer) -> str:
    exit_code, output = postgres_container.exec(
        ["psql", "-U", postgres_container.username, "-c", f"CREATE DATABASE {_DATABASE}"]
    )
    assert exit_code == 0, output
    url = make_url(postgres_container.get_connection_url())
    return url.set(drivername="postgresql+asyncpg", database=_DATABASE).render_as_string(
        hide_password=False
    )


@pytest.fixture
async def session_factory(
    credential_auth_url: str,
) -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(credential_auth_url)
    async with engine.begin() as connection:
        await connection.run_sync(AuthBase.metadata.create_all)

    yield async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as connection:
        await connection.run_sync(AuthBase.metadata.drop_all)
    await engine.dispose()
