import ssl
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from mcp_configs import PostgresSettings, SslMode

CNPG_URL = "postgresql://dummy-user:dummy-password@cluster-rw.db.svc:5432/app"


def test_reads_the_url_the_base_chart_injects(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", CNPG_URL)

    settings = PostgresSettings()

    assert (
        settings.connection_url
        == "postgresql+asyncpg://dummy-user:dummy-password@cluster-rw.db.svc:5432/app"
    )


def test_db_url_wins_over_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", CNPG_URL)
    monkeypatch.setenv(
        "DB_URL", "postgresql://dummy-other-user:dummy-other-password@other-host/other"
    )

    assert "other-host" in PostgresSettings().connection_url


def test_reads_database_url_from_a_dotenv_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(f"DATABASE_URL={CNPG_URL}\n")

    assert PostgresSettings().url is not None


def test_builds_the_url_from_discrete_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "DB_HOST": "db",
        "DB_NAME": "app",
        "DB_USER": "dummy-user",
        "DB_PASSWORD": "dummy@pass/word",
    }.items():
        monkeypatch.setenv(name, value)

    assert (
        PostgresSettings().connection_url
        == "postgresql+asyncpg://dummy-user:dummy%40pass%2Fword@db:5432/app"
    )


def test_brackets_an_ipv6_host_from_discrete_fields() -> None:
    settings = PostgresSettings(
        host="fd00::1", name="app", user="dummy-user", password=SecretStr("dummy-password")
    )

    assert (
        settings.connection_url
        == "postgresql+asyncpg://dummy-user:dummy-password@[fd00::1]:5432/app"
    )


def test_names_the_missing_fields_without_a_url() -> None:
    with pytest.raises(ValidationError, match="missing required fields: DB_HOST, DB_NAME"):
        PostgresSettings(user="dummy-user", password=SecretStr("dummy-password"))


def test_rejects_a_url_that_is_not_postgres() -> None:
    with pytest.raises(ValidationError, match="PostgreSQL connection string"):
        PostgresSettings(url=SecretStr("mysql://dummy-user:dummy-password@db/app"))


def test_rejects_an_unknown_sslmode_in_the_url_without_showing_it() -> None:
    with pytest.raises(ValidationError, match="Unsupported sslmode in DB_URL") as error:
        PostgresSettings(url=SecretStr(f"{CNPG_URL}?sslmode=sometimes"))

    assert "sometimes" not in str(error.value)


def test_moves_sslmode_and_application_name_from_the_url_into_connect_args() -> None:
    url = f"{CNPG_URL}?sslmode=require&channel_binding=prefer&application_name=mcp"

    settings = PostgresSettings(url=SecretStr(url))

    assert settings.connection_url.endswith("/app")
    assert settings.connect_args.get("server_settings") == {"application_name": "mcp"}
    context = settings.connect_args.get("ssl")
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_NONE


def test_drops_the_libpq_parameters_asyncpg_rejects() -> None:
    url = (
        f"{CNPG_URL}?sslmode=verify-full&sslrootcert=/certs/ca.crt&sslcert=/certs/client.crt"
        "&sslkey=/certs/client.key&sslcrl=/certs/ca.crl&sslsni=1&target_session_attrs=read-write"
        "&connect_timeout=10&keepalives=1&options=-c%20statement_timeout%3D5000"
    )

    settings = PostgresSettings(url=SecretStr(url))

    assert settings.connection_url.endswith("/app?target_session_attrs=read-write")


def test_the_url_sslrootcert_wins_over_the_mounted_ca(tmp_path: Path) -> None:
    unreadable_ca = tmp_path / "ca.crt"
    unreadable_ca.write_text("not a certificate")
    settings = PostgresSettings(
        url=SecretStr(f"{CNPG_URL}?sslmode=verify-full&sslrootcert={unreadable_ca}"),
        ssl_root_cert=tmp_path / "absent.crt",
    )

    with pytest.raises(ssl.SSLError):
        _ = settings.connect_args


def test_require_verifies_against_a_mounted_ca(tmp_path: Path) -> None:
    unreadable_ca = tmp_path / "ca.crt"
    unreadable_ca.write_text("not a certificate")
    settings = PostgresSettings(
        url=SecretStr(f"{CNPG_URL}?sslmode=require"), ssl_root_cert=unreadable_ca
    )

    with pytest.raises(ssl.SSLError):
        _ = settings.connect_args


def test_uses_the_chart_sslmode_when_the_url_has_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", CNPG_URL)
    monkeypatch.setenv("PG_DATABASE_SSL_MODE", "verify")

    context = PostgresSettings().connect_args.get("ssl")

    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_the_url_sslmode_wins_over_the_chart(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", f"{CNPG_URL}?sslmode=disable")
    monkeypatch.setenv("PG_DATABASE_SSL_MODE", "verify")

    assert PostgresSettings().connect_args == {"ssl": "disable"}


@pytest.mark.parametrize("ssl_mode", ["disable", "allow", "prefer"])
def test_passes_a_mode_that_may_skip_tls_to_asyncpg_by_name(ssl_mode: SslMode) -> None:
    settings = PostgresSettings(url=SecretStr(CNPG_URL), ssl_mode=ssl_mode)

    assert settings.connect_args == {"ssl": ssl_mode}


def test_verify_ca_checks_the_certificate_but_not_the_host() -> None:
    settings = PostgresSettings(url=SecretStr(CNPG_URL), ssl_mode="verify-ca")

    context = settings.connect_args.get("ssl")

    assert isinstance(context, ssl.SSLContext)
    assert not context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_without_an_sslmode_asyncpg_decides() -> None:
    assert PostgresSettings(url=SecretStr(CNPG_URL)).connect_args == {}


def test_a_missing_ca_file_falls_back_to_the_system_trust_store(tmp_path: Path) -> None:
    settings = PostgresSettings(
        url=SecretStr(CNPG_URL),
        ssl_mode="verify-full",
        ssl_root_cert=tmp_path / "absent.crt",
    )

    assert isinstance(settings.connect_args.get("ssl"), ssl.SSLContext)


def test_keeps_the_password_out_of_its_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", CNPG_URL)

    assert "dummy-password" not in repr(PostgresSettings())


def test_pools_five_connections_with_ten_overflow_by_default() -> None:
    settings = PostgresSettings(url=SecretStr(CNPG_URL))

    assert (settings.pool_size, settings.max_overflow) == (5, 10)


def test_ignores_a_kubernetes_service_link_port_beside_a_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", CNPG_URL)
    monkeypatch.setenv("DB_PORT", "tcp://10.0.0.1:5432")

    assert PostgresSettings().connection_url.endswith("@cluster-rw.db.svc:5432/app")


def test_rejects_a_port_that_is_not_a_number_without_a_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DB_PORT", "tcp://10.0.0.1:5432")

    with pytest.raises(ValidationError, match="DB_PORT"):
        PostgresSettings(
            host="db", name="app", user="dummy-user", password=SecretStr("dummy-password")
        )


def test_reads_the_chart_sslmode_in_any_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PG_DATABASE_SSL_MODE", "VERIFY-FULL")

    settings = PostgresSettings(url=SecretStr(CNPG_URL))

    assert settings.ssl_mode == "verify-full"
