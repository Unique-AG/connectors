import asyncio
import ssl
from collections.abc import Generator
from pathlib import Path
from typing import cast
from urllib.parse import quote, urlencode

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.community.postgres import PostgresContainer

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

    with pytest.raises(ValidationError, match="port"):
        PostgresSettings(
            host="db", name="app", user="dummy-user", password=SecretStr("dummy-password")
        )


def test_reads_the_chart_sslmode_in_any_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PG_DATABASE_SSL_MODE", "VERIFY-FULL")

    settings = PostgresSettings(url=SecretStr(CNPG_URL))

    assert settings.ssl_mode == "verify-full"


RESERVED_PASSWORDS = [
    pytest.param("pa#ss", id="#"),
    pytest.param("pa?ss", id="?"),
    pytest.param("pa/ss", id="/"),
    pytest.param("pa@ss", id="@"),
    pytest.param("pa:ss", id=":"),
    pytest.param("pa%ss", id="%"),
    pytest.param("pa+ss", id="+"),
    pytest.param("pa[ss", id="["),
    pytest.param("pa]ss", id="]"),
    pytest.param("pa ss", id="space"),
    pytest.param("pä密ss", id="non-ASCII"),
    pytest.param("p@ss#w0rd/1?%+[]: ä密", id="all of them"),
]


@pytest.mark.parametrize("password", RESERVED_PASSWORDS)
def test_an_encoded_url_round_trips_the_password(password: str) -> None:
    url = f"postgresql://dummy-user:{quote(password, safe='')}@db:5432/app"

    connection_url = make_url(PostgresSettings(url=SecretStr(url)).connection_url)

    assert connection_url.password == password
    assert (connection_url.host, connection_url.database) == ("db", "app")


@pytest.mark.parametrize("password", RESERVED_PASSWORDS)
def test_discrete_fields_round_trip_the_password(password: str) -> None:
    settings = PostgresSettings(
        host="db", name="app", user="dummy-user", password=SecretStr(password)
    )

    connection_url = make_url(settings.connection_url)

    assert connection_url.password == password
    assert (connection_url.host, connection_url.database) == ("db", "app")


def _set_chart_structured_env(monkeypatch: pytest.MonkeyPatch, password: str) -> None:
    """What the base chart injects in structured mode, `DATABASE_URL` composed unencoded."""
    for name, value in {
        "POSTGRESQL_HOST": "db",
        "POSTGRESQL_PORT": "6432",
        "POSTGRESQL_DATABASE": "app",
        "POSTGRESQL_USERNAME": "dummy-user",
        "POSTGRESQL_PASSWORD": password,
        "POSTGRESQL_SSL_MODE": "require",
        "DATABASE_URL": f"postgresql://dummy-user:{password}@db:6432/app?sslmode=require",
    }.items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize("password", RESERVED_PASSWORDS)
def test_the_chart_parts_win_over_the_url_composed_from_them(
    password: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_chart_structured_env(monkeypatch, password)

    settings = PostgresSettings()
    url = make_url(settings.connection_url)

    assert (url.username, url.password) == ("dummy-user", password)
    assert (url.host, url.port, url.database) == ("db", 6432, "app")
    assert isinstance(settings.connect_args.get("ssl"), ssl.SSLContext)


@pytest.mark.parametrize("name", ["DATABASE_URL", "DB_URL"])
def test_an_explicit_url_wins_over_the_chart_parts(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_chart_structured_env(monkeypatch, "dummy#password")
    monkeypatch.setenv(name, CNPG_URL)

    assert "cluster-rw.db.svc:5432" in PostgresSettings().connection_url


def test_reads_the_chart_parts_without_a_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_chart_structured_env(monkeypatch, "dummy#password\n")
    monkeypatch.delenv("DATABASE_URL")

    assert make_url(PostgresSettings().connection_url).password == "dummy#password"


def test_discrete_fields_win_over_the_chart_parts_without_a_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_chart_structured_env(monkeypatch, "dummy-password")
    monkeypatch.delenv("DATABASE_URL")
    for name, value in {"DB_HOST": "other-host", "DB_NAME": "app", "DB_USER": "dummy"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("DB_PASSWORD", "dummy-password")

    assert "@other-host:5432/app" in PostgresSettings().connection_url


def test_neighbouring_variables_do_not_stop_the_chart_url_being_rebuilt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_chart_structured_env(monkeypatch, "dummy%23pw")
    for name, value in {
        "DB_HOST": "other-host",
        "DB_PORT": "tcp://10.0.0.1:5432",
        "PG_DATABASE_SSL_MODE": "disable",
    }.items():
        monkeypatch.setenv(name, value)

    url = make_url(PostgresSettings().connection_url)

    assert (url.host, url.port, url.password) == ("db", 6432, "dummy%23pw")


def test_strips_line_breaks_only_after_comparing_with_the_composed_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_chart_structured_env(monkeypatch, "dummy%23pw\n")

    assert make_url(PostgresSettings().connection_url).password == "dummy%23pw"


CONTAINER_PASSWORD = "p@ss#w0rd/1?%+[]:"


@pytest.fixture(scope="module")
def postgres() -> Generator[PostgresContainer]:
    with PostgresContainer(
        "postgres:17-alpine", username="svc", password=CONTAINER_PASSWORD, dbname="app", driver=None
    ) as container:
        yield container


def _select_one(settings: PostgresSettings) -> int:
    """`SELECT 1` through the engine a service makes from these settings."""

    async def run() -> int:
        engine = create_async_engine(
            settings.connection_url, connect_args=dict(settings.connect_args)
        )
        try:
            async with engine.connect() as connection:
                return cast(int, (await connection.execute(text("SELECT 1"))).scalar_one())
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_connects_with_an_encoded_database_url(
    postgres: PostgresContainer, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = postgres.get_container_host_ip()
    port = postgres.get_exposed_port(5432)
    password = quote(CONTAINER_PASSWORD, safe="")
    monkeypatch.setenv("DATABASE_URL", f"postgresql://svc:{password}@{host}:{port}/app")

    assert _select_one(PostgresSettings()) == 1


def test_connects_with_the_unencoded_password_as_a_discrete_field(
    postgres: PostgresContainer, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in {
        "DB_HOST": postgres.get_container_host_ip(),
        "DB_PORT": str(postgres.get_exposed_port(5432)),
        "DB_NAME": "app",
        "DB_USER": "svc",
        "DB_PASSWORD": CONTAINER_PASSWORD,
    }.items():
        monkeypatch.setenv(name, value)

    assert _select_one(PostgresSettings()) == 1


def test_connects_in_the_charts_structured_mode(
    postgres: PostgresContainer, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = postgres.get_container_host_ip()
    port = postgres.get_exposed_port(5432)
    for name, value in {
        "POSTGRESQL_HOST": host,
        "POSTGRESQL_PORT": str(port),
        "POSTGRESQL_DATABASE": "app",
        "POSTGRESQL_USERNAME": "svc",
        "POSTGRESQL_PASSWORD": CONTAINER_PASSWORD,
        "POSTGRESQL_SSL_MODE": "disable",
        "DATABASE_URL": f"postgresql://svc:{CONTAINER_PASSWORD}@{host}:{port}/app?sslmode=disable",
    }.items():
        monkeypatch.setenv(name, value)

    assert _select_one(PostgresSettings()) == 1


def test_encodes_a_raw_password_in_an_explicit_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://dummy-user:p@s[s]@db/app")

    settings = PostgresSettings()

    assert settings.dsn == "postgresql://dummy-user:p%40s%5Bs%5D@db/app"
    assert settings.connection_url == "postgresql+asyncpg://dummy-user:p%40s%5Bs%5D@db/app"
    assert settings.passwords() == ("p@s[s]",)


def test_a_rejected_url_keeps_the_password_out_of_the_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://dummy-user:hunter2\u2100x@db:nope/app")

    with pytest.raises(ValidationError) as error:
        PostgresSettings()

    assert "hunter2" not in str(error.value)


def test_connects_with_the_address_and_password_in_query_parameters(
    postgres: PostgresContainer, monkeypatch: pytest.MonkeyPatch
) -> None:
    query = urlencode(
        {
            "host": postgres.get_container_host_ip(),
            "port": postgres.get_exposed_port(5432),
            "password": CONTAINER_PASSWORD,
            "command_timeout": 5,
        }
    )
    monkeypatch.setenv("DATABASE_URL", f"postgresql://svc:wrong@nowhere.invalid/app?{query}")

    assert _select_one(PostgresSettings()) == 1


def test_keeps_the_query_parameters_asyncpg_takes(monkeypatch: pytest.MonkeyPatch) -> None:
    query = "command_timeout=5&database=app&host=db&password=p&port=5432&user=svc"
    monkeypatch.setenv("DATABASE_URL", f" postgresql://u:p@h/d?{query}&timeout=1\n")

    assert PostgresSettings().connection_url == f"postgresql+asyncpg://u:p@h/d?{query}"


def test_dsn_keeps_only_the_urls_own_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "DATABASE_URL", "postgres://dummy-user:p%23ss@db/app?sslmode=verify&channel_binding=require"
    )
    monkeypatch.setenv("PG_DATABASE_SSL_MODE", "disable")

    settings = PostgresSettings()

    assert settings.dsn == "postgresql://dummy-user:p%23ss@db/app?sslmode=verify-full"
    assert settings.passwords() == ("p#ss",)


def test_is_not_configured_when_the_environment_names_no_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DB_PORT", "tcp://10.0.0.1:5432")
    monkeypatch.setenv("POSTGRESQL_PORT", "tcp://10.0.0.1:5432")

    assert PostgresSettings.from_env_if_configured() is None


def test_a_partial_configuration_still_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_HOST", "db")

    with pytest.raises(ValidationError, match="DB_NAME"):
        PostgresSettings.from_env_if_configured()


def test_partial_chart_parts_still_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRESQL_HOST", "db")

    with pytest.raises(ValidationError, match="DB_PASSWORD"):
        PostgresSettings.from_env_if_configured()
