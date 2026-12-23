"""The logins the chart's `authMode: workload_identity` makes, against a Postgres with TLS that
takes only the current token as the password. Entra itself is faked.
"""

from collections.abc import Generator
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from azure.core.credentials import AccessToken
import azure.identity
import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from testcontainers.community.postgres import PostgresContainer

from polixis_mcp.persistence import postgres_store
from polixis_mcp.persistence.database import create_database
from polixis_mcp.persistence.database import DatabaseSettings
from polixis_mcp.persistence.database import open_database

_SERVICE_ROOT = Path(__file__).parent.parent
_IDENTITY = "id-polixis-mcp"

pytestmark = pytest.mark.skipif(
    bool(os.environ.get("TEST_DB_URL")), reason="needs a container of its own to turn TLS on"
)


_MAKE_CERTIFICATE = """
cd "$PGDATA" && openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \\
  -addext subjectAltName=DNS:localhost -keyout server.key -out server.crt 2>/dev/null \\
  && chown postgres server.key server.crt && chmod 600 server.key && cat server.crt
"""


class Entra:
    """Issues tokens, and makes the server take only the newest one, as if the others expired."""

    def __init__(self, postgres: PostgresContainer) -> None:
        self._postgres: PostgresContainer = postgres
        self._issued: int = 0
        self.token: str = ""
        self.renew()

    def renew(self) -> None:
        self._issued += 1
        self.token = f"dummy-token-{self._issued}"
        _psql(self._postgres, f"ALTER ROLE \"{_IDENTITY}\" PASSWORD '{self.token}'")

    def get_token(self, *_scopes: str) -> AccessToken:
        return AccessToken(self.token, 0)


def _psql(postgres: PostgresContainer, statement: str) -> None:
    result = postgres.exec(["psql", "-U", "test", "-v", "ON_ERROR_STOP=1", "-c", statement])
    assert result.exit_code == 0, result.output


@pytest.fixture(scope="module")
def postgres(tmp_path_factory: pytest.TempPathFactory) -> Generator[tuple[PostgresContainer, Path]]:
    ca_file = tmp_path_factory.mktemp("ca") / "ca.crt"
    with PostgresContainer("postgres:17", driver=None) as container:
        result = container.exec(["sh", "-c", _MAKE_CERTIFICATE])
        assert result.exit_code == 0, result.output
        ca_file.write_bytes(result.output)
        _psql(container, "ALTER SYSTEM SET ssl = on")
        _psql(container, "SELECT pg_reload_conf()")
        _psql(container, f'CREATE ROLE "{_IDENTITY}" LOGIN')
        _psql(container, f'CREATE DATABASE "polixis-mcp-qa" OWNER "{_IDENTITY}"')
        yield container, ca_file


@pytest.fixture
def entra(postgres: tuple[PostgresContainer, Path], monkeypatch: pytest.MonkeyPatch) -> Entra:
    container, ca_file = postgres
    entra = Entra(container)
    monkeypatch.setattr(azure.identity, "WorkloadIdentityCredential", lambda: entra)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DB_URL", raising=False)
    for name, value in {
        "DATABASE_AUTH_MODE": "workload_identity",
        "POSTGRESQL_HOST": "localhost",
        "POSTGRESQL_PORT": str(container.get_exposed_port(5432)),
        "POSTGRESQL_DATABASE": "polixis-mcp-qa",
        "POSTGRESQL_USERNAME": _IDENTITY,
        "POSTGRESQL_SSL_MODE": "verify",
        "DB_SSL_ROOT_CERT": str(ca_file),
    }.items():
        monkeypatch.setenv(name, value)
    return entra


@pytest.fixture
def migrated(entra: Entra) -> Entra:
    """Migrated as the chart's hook does it, with the same login."""
    command.upgrade(Config(str(_SERVICE_ROOT / "alembic.ini")), "head")
    return entra


async def test_the_app_connects_again_after_its_token_expired(migrated: Entra) -> None:
    database = create_database(DatabaseSettings())
    async with open_database(database), database() as first:
        assert await first.scalar(text("SELECT current_user")) == _IDENTITY
        migrated.renew()
        async with database() as second:
            assert await second.scalar(
                text("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
            )
        assert await first.scalar(text("SELECT 1")) == 1


async def test_the_sign_in_store_connects_with_a_token(migrated: Entra) -> None:
    migrated.renew()
    async with postgres_store(DatabaseSettings()) as store:
        await store.put(key="dummy-key", value={"dummy": "value"})
        assert await store.get(key="dummy-key") == {"dummy": "value"}


async def test_an_expired_token_is_refused(
    migrated: Entra, monkeypatch: pytest.MonkeyPatch
) -> None:
    expired = migrated.token
    migrated.renew()
    monkeypatch.setattr(migrated, "token", expired)

    with pytest.raises(OperationalError, match="password authentication failed"):
        async with open_database(create_database(DatabaseSettings())):
            pass
