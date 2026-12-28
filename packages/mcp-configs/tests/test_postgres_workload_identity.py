import inspect
import ssl
from collections.abc import Iterator
from pathlib import Path

import azure.identity
import pytest
from azure.core.credentials import AccessToken
from pydantic import SecretStr, ValidationError

from mcp_configs import PostgresSettings

CHART_ENVIRONMENT = {
    "DATABASE_AUTH_MODE": "workload_identity",
    "POSTGRESQL_HOST": "server.postgres.database.azure.com",
    "POSTGRESQL_PORT": "5432",
    "POSTGRESQL_DATABASE": "dummy-mcp-qa",
    "POSTGRESQL_USERNAME": "id-dummy-mcp",
    "POSTGRESQL_SSL_MODE": "verify",
}


class FakeCredential:
    """Stands in for `WorkloadIdentityCredential`, which exchanges the pod's token with Entra."""

    created: int = 0
    scopes: list[str] = []
    tokens: Iterator[str] = iter(())

    def __init__(self) -> None:
        FakeCredential.created += 1

    def get_token(self, *scopes: str) -> AccessToken:
        FakeCredential.scopes = [*FakeCredential.scopes, *scopes]
        return AccessToken(next(FakeCredential.tokens), 0)


@pytest.fixture
def credential(monkeypatch: pytest.MonkeyPatch) -> type[FakeCredential]:
    FakeCredential.created = 0
    FakeCredential.scopes = []
    FakeCredential.tokens = iter(("dummy-token-1", "dummy-token-2"))
    monkeypatch.setattr(azure.identity, "WorkloadIdentityCredential", FakeCredential)
    return FakeCredential


@pytest.fixture
def chart_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in CHART_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)


async def _password(settings: PostgresSettings) -> str:
    provider = settings.connect_args.get("password")
    assert provider is not None
    password = provider()
    assert inspect.isawaitable(password)
    return await password


@pytest.mark.usefixtures("chart_environment", "credential")
def test_reads_the_connection_the_base_chart_injects_without_a_password() -> None:
    assert (
        PostgresSettings().connection_url
        == "postgresql+asyncpg://id-dummy-mcp@server.postgres.database.azure.com:5432/dummy-mcp-qa"
    )


@pytest.mark.usefixtures("chart_environment")
async def test_asks_for_a_postgres_token_for_every_new_connection(
    credential: type[FakeCredential],
) -> None:
    settings = PostgresSettings()

    assert [await _password(settings), await _password(settings)] == [
        "dummy-token-1",
        "dummy-token-2",
    ]
    assert credential.scopes == ["https://ossrdbms-aad.database.windows.net/.default"] * 2


@pytest.mark.usefixtures("chart_environment")
async def test_keeps_one_credential_so_its_token_cache_is_used(
    credential: type[FakeCredential],
) -> None:
    settings = PostgresSettings()

    await _password(settings)
    await _password(settings)

    assert credential.created == 1


@pytest.mark.usefixtures("chart_environment", "credential")
def test_verifies_the_server_before_it_sends_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POSTGRESQL_SSL_MODE")

    tls = PostgresSettings().connect_args.get("ssl")

    assert isinstance(tls, ssl.SSLContext)
    assert tls.check_hostname
    assert tls.verify_mode is ssl.CERT_REQUIRED


@pytest.mark.usefixtures("chart_environment")
@pytest.mark.parametrize("mode", ["disable", "allow", "prefer", "require", "verify-ca"])
def test_rejects_a_tls_mode_that_can_send_the_token_to_another_server(
    mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POSTGRESQL_SSL_MODE", mode)

    with pytest.raises(ValidationError, match="needs the TLS mode verify or verify-full"):
        PostgresSettings()


@pytest.mark.usefixtures("chart_environment")
@pytest.mark.parametrize("name", ["DATABASE_URL", "DB_PASSWORD"])
def test_rejects_a_password_login_beside_it(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(name, "postgresql://dummy-user:dummy-password@db/app")

    with pytest.raises(ValidationError, match="takes no DB_URL and no DB_PASSWORD") as error:
        PostgresSettings()

    assert "dummy-password" not in str(error.value)


def test_names_the_missing_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_AUTH_MODE", "workload_identity")

    with pytest.raises(
        ValidationError, match="missing required fields: DB_HOST, DB_NAME, DB_USER"
    ) as error:
        PostgresSettings()

    assert "DB_PASSWORD" not in str(error.value)


@pytest.mark.usefixtures("chart_environment")
def test_a_pod_without_an_identity_fails_before_it_connects() -> None:
    with pytest.raises(ValueError, match="AZURE_FEDERATED_TOKEN_FILE|tenant_id"):
        _ = PostgresSettings().connect_args


def test_password_login_stays_the_default_and_gets_no_token(tmp_path: Path) -> None:
    settings = PostgresSettings(
        url=SecretStr("postgresql://dummy-user:dummy-password@db/app"),
        ssl_root_cert=tmp_path / "ca.crt",
    )

    assert settings.auth_mode == "password"
    assert "password" not in settings.connect_args


def test_the_chart_s_password_login_still_connects_with_its_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "postgresql://dummy-user:dummy-password@db:5432/app"
    for name, value in {**CHART_ENVIRONMENT, "DATABASE_AUTH_MODE": "password"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("DATABASE_URL", f"{url}?sslmode=disable")

    settings = PostgresSettings()

    assert settings.connection_url == url.replace("postgresql", "postgresql+asyncpg", 1)
    assert settings.connect_args == {"ssl": "disable"}
