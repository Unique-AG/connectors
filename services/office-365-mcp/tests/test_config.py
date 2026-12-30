import importlib
import math
import ssl
from collections.abc import Awaitable, Callable
from typing import Protocol, cast

import asyncpg
import azure.identity
import certifi
import pytest
from asyncpg import connect_utils
from azure.core.credentials import AccessToken
from kiota_http.middleware.options.retry_handler_option import RetryHandlerOption
from pydantic import ValidationError
from pydantic_settings import BaseSettings
from testcontainers.community.postgres import PostgresContainer

from office_365_mcp.config import (
    ORGANIZATIONS,
    AppConfig,
    AppEnv,
    DatabaseConfig,
    EntraConfig,
    asyncpg_dsn,
)
from office_365_mcp.graph_client import GraphSettings, create_graph_transport

_TENANT_ID = "8a9c3c47-0f9e-4a24-9b1e-2f0d5c6b7a81"
_ANOTHER_TENANT_ID = "0f1e2d3c-4b5a-4697-8899-aabbccddeeff"
_CLIENT_ID = "1f2e3d4c-5b6a-7988-9a0b-1c2d3e4f5061"


# asyncpg ships no type information, so both seams into it are narrowed once here.
class _ConnectionParameters(Protocol):
    @property
    def server_settings(self) -> dict[str, str] | None: ...


class _Connection(Protocol):
    async def fetchval(self, query: str, /) -> object: ...
    async def close(self) -> None: ...


type _ParseResult = tuple[object, _ConnectionParameters]

_parse_connect_dsn_and_args = cast(
    "Callable[..., _ParseResult]",
    connect_utils._parse_connect_dsn_and_args,  # pyright: ignore[reportPrivateUsage]
)
_connect = cast("Callable[[str], Awaitable[_Connection]]", asyncpg.connect)


def _parse_connect_args(dsn: str) -> _ParseResult:
    """asyncpg runs this parser before it opens a socket, so it answers what asyncpg makes of a
    string without a server. `asyncpg.connect` would attempt a TCP connection per case."""
    return _parse_connect_dsn_and_args(
        dsn=dsn,
        host=None,
        port=None,
        user=None,
        password=None,
        passfile=None,
        database=None,
        ssl=None,
        service=None,
        servicefile=None,
        direct_tls=False,
        server_settings=None,
        target_session_attrs="any",
        krbsrvname=None,
        gsslib="gssapi",
    )


def _asyncpg_parses(dsn: str) -> bool:
    """`TypeError` is deliberately not caught: it means `_parse_connect_args` no longer matches
    asyncpg's signature, and swallowing it would read as "asyncpg rejects everything"."""
    try:
        _ = _parse_connect_args(dsn)
    except TypeError:
        raise
    except Exception:
        return False
    return True


_DSN_MATRIX: list[tuple[str, str]] = [
    ("postgresql://u:p@h:5432/db", "postgresql://u:p@h:5432/db"),
    # asyncpg rejects SQLAlchemy's `+asyncpg` suffix.
    ("postgresql+asyncpg://u:p@h:5432/db", "postgresql://u:p@h:5432/db"),
    # libpq's short form, emitted by Heroku, Azure and operator-generated secrets.
    ("postgres://u:p@h:5432/db", "postgresql://u:p@h:5432/db"),
    # `verify` is libpq's alias for `verify-full`; asyncpg knows only the long spelling.
    (
        "postgresql://u:p@h:5432/db?sslmode=verify",
        "postgresql://u:p@h:5432/db?sslmode=verify-full",
    ),
    ("postgresql://u:p@h:5432/db?sslmode=disable", "postgresql://u:p@h:5432/db?sslmode=disable"),
    ("postgresql://u:p@h:5432/db?sslmode=allow", "postgresql://u:p@h:5432/db?sslmode=allow"),
    ("postgresql://u:p@h:5432/db?sslmode=prefer", "postgresql://u:p@h:5432/db?sslmode=prefer"),
    ("postgresql://u:p@h:5432/db?sslmode=require", "postgresql://u:p@h:5432/db?sslmode=require"),
    # NOT widened to verify-full: verify-ca checks the CA chain and deliberately not the hostname.
    (
        "postgresql://u:p@h:5432/db?sslmode=verify-ca",
        "postgresql://u:p@h:5432/db?sslmode=verify-ca",
    ),
    (
        "postgresql://u:p@h:5432/db?sslmode=verify-full",
        "postgresql://u:p@h:5432/db?sslmode=verify-full",
    ),
    # asyncpg forwards the unrecognised key as a server setting, which Postgres then refuses.
    ("postgresql://u:p@h:5432/db?channel_binding=require", "postgresql://u:p@h:5432/db"),
    (
        "postgresql://u:p@h:5432/db?sslmode=verify&channel_binding=require",
        "postgresql://u:p@h:5432/db?sslmode=verify-full",
    ),
    # Decoding `p%40ss` to `p@ss` would put a second `@` in the netloc and reparse the host `ss@h`.
    ("postgresql://u:p%40ss@h:5432/db", "postgresql://u:p%40ss@h:5432/db"),
    ("postgresql://u:p%3Ass%25x@h:5432/db", "postgresql://u:p%3Ass%25x@h:5432/db"),
    # Without its brackets an IPv6 literal's colons read as a port separator.
    ("postgresql://u:p@[::1]:5432/db", "postgresql://u:p@[::1]:5432/db"),
    (
        "postgresql://u:p@[::1]:5432/db?sslmode=verify",
        "postgresql://u:p@[::1]:5432/db?sslmode=verify-full",
    ),
    ("postgresql://u:p@h/db", "postgresql://u:p@h/db"),
    (
        "postgres://u:p%40ss@h/db?sslmode=verify&channel_binding=require",
        "postgresql://u:p%40ss@h/db?sslmode=verify-full",
    ),
]

_DSN_IDS = [dsn_in for dsn_in, _ in _DSN_MATRIX]


class TestAsyncpgDsn:
    @pytest.mark.parametrize(("given", "expected"), _DSN_MATRIX, ids=_DSN_IDS)
    def test_rewrites_to_the_dsn_asyncpg_accepts(self, given: str, expected: str) -> None:
        assert asyncpg_dsn(given) == expected

    def test_rejects_non_postgres_schemes(self) -> None:
        with pytest.raises(ValueError, match="PostgreSQL"):
            asyncpg_dsn("mysql://user:pass@db:3306/office")

    def test_rejects_an_sslmode_that_is_neither_libpqs_nor_asyncpgs(self) -> None:
        with pytest.raises(ValueError, match="sslmode"):
            asyncpg_dsn("postgresql://u:p@h:5432/db?sslmode=verify-everything")


@pytest.fixture
def _sslroot(monkeypatch: pytest.MonkeyPatch) -> None:
    """For `sslmode=verify-ca` and `verify-full`, asyncpg loads a root certificate while
    *parsing*, defaulting to `~/.postgresql/root.crt`, which exists on no CI runner.
    `PGSSLROOTCERT` is asyncpg's own override for that path."""
    monkeypatch.setenv("PGSSLROOTCERT", certifi.where())


class TestAsyncpgItselfAcceptsWhatWeProduce:
    @pytest.mark.parametrize(("given", "expected"), _DSN_MATRIX, ids=_DSN_IDS)
    @pytest.mark.usefixtures("_sslroot")
    def test_asyncpg_parses_every_rewritten_dsn(self, given: str, expected: str) -> None:
        assert _asyncpg_parses(asyncpg_dsn(given))
        assert _asyncpg_parses(expected)

    @pytest.mark.parametrize(
        "rejected",
        [
            "postgresql://u:p@h:5432/db?sslmode=verify",
            "postgresql+asyncpg://u:p@h:5432/db",
        ],
    )
    @pytest.mark.usefixtures("_sslroot")
    def test_asyncpg_rejects_the_raw_form_each_rewrite_exists_for(self, rejected: str) -> None:
        assert not _asyncpg_parses(rejected)
        assert _asyncpg_parses(asyncpg_dsn(rejected))

    def test_channel_binding_survives_parsing_as_a_server_setting(self) -> None:
        """asyncpg's parser *accepts* it, and Postgres then refuses the startup packet with
        `unrecognized configuration parameter`, so a parse check alone would call this DSN fine."""
        _, params = _parse_connect_args(
            "postgresql://u:p@h:5432/db?channel_binding=require",
        )
        assert params.server_settings == {"channel_binding": "require"}

        _, rewritten = _parse_connect_args(
            asyncpg_dsn("postgresql://u:p@h:5432/db?channel_binding=require"),
        )
        assert not rewritten.server_settings


def _set_a_multi_tenant_app(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENTRA_TENANT_ID", ORGANIZATIONS)
    monkeypatch.setenv("ENTRA_CLIENT_ID", _CLIENT_ID)
    monkeypatch.setenv("ENTRA_CLIENT_SECRET", "s3cr3t")


class TestEntraConfig:
    def test_reads_the_app_registration_from_the_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ENTRA_TENANT_ID", _TENANT_ID)
        monkeypatch.setenv("ENTRA_CLIENT_ID", _CLIENT_ID)
        monkeypatch.setenv("ENTRA_CLIENT_SECRET", "s3cr3t")

        # Required fields with no defaults read as missing arguments to pyright.
        config = EntraConfig()  # pyright: ignore[reportCallIssue]

        assert config.tenant_id == _TENANT_ID
        assert config.client_id == _CLIENT_ID
        assert config.client_secret.get_secret_value() == "s3cr3t"
        assert config.allowed_tenant_ids == frozenset()

    @pytest.mark.parametrize(
        ("written", "allowed"),
        [
            pytest.param("", frozenset[str](), id="empty"),
            pytest.param(_TENANT_ID, frozenset({_TENANT_ID}), id="one"),
            pytest.param(
                f"{_TENANT_ID},{_ANOTHER_TENANT_ID}",
                frozenset({_TENANT_ID, _ANOTHER_TENANT_ID}),
                id="several",
            ),
            pytest.param(
                f"  {_TENANT_ID} , {_ANOTHER_TENANT_ID}  ",
                frozenset({_TENANT_ID, _ANOTHER_TENANT_ID}),
                id="padded",
            ),
            pytest.param(_TENANT_ID.upper(), frozenset({_TENANT_ID}), id="upper-case"),
            pytest.param(f"{{{_TENANT_ID}}}", frozenset({_TENANT_ID}), id="braced"),
        ],
    )
    def test_an_operator_lists_the_allowed_tenants_separated_by_commas(
        self, monkeypatch: pytest.MonkeyPatch, written: str, allowed: frozenset[str]
    ) -> None:
        _set_a_multi_tenant_app(monkeypatch)
        monkeypatch.setenv("ENTRA_ALLOWED_TENANT_IDS", written)

        config = EntraConfig()  # pyright: ignore[reportCallIssue]

        assert config.allowed_tenant_ids == allowed

    def test_an_entry_that_is_not_a_guid_stops_startup(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_a_multi_tenant_app(monkeypatch)
        monkeypatch.setenv("ENTRA_ALLOWED_TENANT_IDS", f"{_TENANT_ID},contoso.onmicrosoft.com")

        with pytest.raises(ValidationError, match="'contoso.onmicrosoft.com', which is not a"):
            EntraConfig()  # pyright: ignore[reportCallIssue]

    def test_the_secret_is_not_in_the_repr(self) -> None:
        config = EntraConfig.model_validate(
            {"tenant_id": _TENANT_ID, "client_id": _CLIENT_ID, "client_secret": "s3cr3t"}
        )

        assert "s3cr3t" not in repr(config)

    @pytest.mark.parametrize("field", ["tenant_id", "client_id", "client_secret"])
    def test_every_field_is_required(self, field: str, monkeypatch: pytest.MonkeyPatch) -> None:
        supplied = {"tenant_id": _TENANT_ID, "client_id": _CLIENT_ID, "client_secret": "s3cr3t"}
        del supplied[field]
        for name in ("ENTRA_TENANT_ID", "ENTRA_CLIENT_ID", "ENTRA_CLIENT_SECRET"):
            monkeypatch.delenv(name, raising=False)

        with pytest.raises(ValidationError, match=field):
            EntraConfig.model_validate(supplied)

    @pytest.mark.parametrize("field", ["tenant_id", "client_id", "client_secret"])
    def test_an_empty_value_is_not_a_value(self, field: str) -> None:
        """An unset variable in a Helm overlay arrives as an empty string, not as absent."""
        supplied = {"tenant_id": _TENANT_ID, "client_id": _CLIENT_ID, "client_secret": "s3cr3t"}
        supplied[field] = ""

        with pytest.raises(ValidationError, match=field):
            EntraConfig.model_validate(supplied)

    @pytest.mark.parametrize("tenant_id", ["common", "consumers", "Common"])
    def test_rejects_an_authority_that_admits_personal_accounts(self, tenant_id: str) -> None:
        with pytest.raises(ValidationError, match="ENTRA_TENANT_ID"):
            EntraConfig.model_validate(
                {"tenant_id": tenant_id, "client_id": _CLIENT_ID, "client_secret": "s3cr3t"}
            )

    @pytest.mark.parametrize("tenant_id", ["organizations", "Organizations"])
    def test_accepts_the_organizations_authority_however_it_is_spelled(
        self, tenant_id: str
    ) -> None:
        config = EntraConfig.model_validate(
            {"tenant_id": tenant_id, "client_id": _CLIENT_ID, "client_secret": "s3cr3t"}
        )

        assert config.tenant_id == ORGANIZATIONS
        assert config.multi_tenant is True

    def test_one_tenant_is_not_multi_tenant(self) -> None:
        config = EntraConfig.model_validate(
            {"tenant_id": _TENANT_ID, "client_id": _CLIENT_ID, "client_secret": "s3cr3t"}
        )

        assert config.multi_tenant is False


class TestPublicBaseUrl:
    def test_the_local_default_is_allowed_outside_production(self) -> None:
        config = AppConfig(app_env=AppEnv.DEVELOPMENT)

        assert config.issuer == "http://localhost:9544"

    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost:9544",
            "http://127.0.0.1:9544",
            "http://[::1]:9544",
            # A bind address, not somewhere a client can reach this service.
            "http://0.0.0.0:9544",
            "http://[::]:9544",
        ],
    )
    def test_production_rejects_a_url_no_client_can_reach(self, url: str) -> None:
        with pytest.raises(ValueError, match="PUBLIC_BASE_URL"):
            AppConfig.model_validate({"app_env": AppEnv.PRODUCTION, "public_base_url": url})

    def test_production_rejects_a_cleartext_url(self) -> None:
        """Every OAuth endpoint is published under this URL, and the provider only warns
        about http."""
        with pytest.raises(ValueError, match="https"):
            AppConfig.model_validate(
                {"app_env": AppEnv.PRODUCTION, "public_base_url": "http://office-365-mcp.example"}
            )

    def test_a_cleartext_url_is_allowed_outside_production(self) -> None:
        config = AppConfig.model_validate(
            {"app_env": AppEnv.DEVELOPMENT, "public_base_url": "http://office-365-mcp.example"}
        )

        assert config.issuer == "http://office-365-mcp.example"

    def test_rejects_malformed_public_base_url(self) -> None:
        with pytest.raises(ValidationError):
            AppConfig.model_validate(
                {"app_env": AppEnv.DEVELOPMENT, "public_base_url": "not-a-url"}
            )

    def test_production_accepts_a_real_public_url(self) -> None:
        config = AppConfig.model_validate(
            {"app_env": AppEnv.PRODUCTION, "public_base_url": "https://office-365-mcp.example"}
        )

        assert config.issuer == "https://office-365-mcp.example"

    def test_the_issuer_never_carries_a_trailing_slash(self) -> None:
        config = AppConfig.model_validate(
            {"app_env": AppEnv.PRODUCTION, "public_base_url": "https://office-365-mcp.example/"}
        )

        assert config.issuer == "https://office-365-mcp.example"

    def test_the_parsed_url_is_available_for_host_and_scheme_checks(self) -> None:
        config = AppConfig.model_validate(
            {"app_env": AppEnv.PRODUCTION, "public_base_url": "https://office-365-mcp.example"}
        )

        assert config.public_base_url.scheme == "https"
        assert config.public_base_url.host == "office-365-mcp.example"

    def test_production_is_the_default_env_so_the_bare_default_is_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("APP_ENV", raising=False)
        monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)

        with pytest.raises(ValueError, match="PUBLIC_BASE_URL"):
            AppConfig()


class TestTheGraphTimeoutBudget:
    """They live on `AppConfig` because `graph_client/` may not read config. `tests/test_app.py`
    asserts the translation into `GraphSettings`; this is only what the config accepts."""

    def test_the_defaults_are_the_interactive_budget_the_transport_was_built_with(self) -> None:
        config = AppConfig(app_env=AppEnv.DEVELOPMENT)

        assert config.graph_request_timeout_seconds == 30.0
        assert config.graph_connect_timeout_seconds == 10.0
        assert config.graph_max_retries == 3

    def test_an_operator_sets_all_three_from_the_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("APP_ENV", "development")
        monkeypatch.setenv("GRAPH_REQUEST_TIMEOUT_SECONDS", "45.5")
        monkeypatch.setenv("GRAPH_CONNECT_TIMEOUT_SECONDS", "5")
        monkeypatch.setenv("GRAPH_MAX_RETRIES", "1")

        config = AppConfig()

        assert config.graph_request_timeout_seconds == 45.5
        assert config.graph_connect_timeout_seconds == 5.0
        assert config.graph_max_retries == 1

    @pytest.mark.parametrize(
        "field", ["graph_request_timeout_seconds", "graph_connect_timeout_seconds"]
    )
    @pytest.mark.parametrize("value", [0, -1])
    def test_a_timeout_is_a_deadline_and_so_is_positive(self, field: str, value: float) -> None:
        """`0` is not "unbounded" to httpx: it is a deadline already passed, and would time every
        Graph call out before it left the process."""
        with pytest.raises(ValidationError, match=field):
            AppConfig.model_validate({"app_env": AppEnv.DEVELOPMENT, field: value})

    def test_giving_up_on_the_first_throttle_is_allowed(self) -> None:
        """Zero retries is a real choice, unlike a zero timeout: it answers the caller instead of
        waiting out a `Retry-After`."""
        config = AppConfig.model_validate({"app_env": AppEnv.DEVELOPMENT, "graph_max_retries": 0})

        assert config.graph_max_retries == 0

    def test_a_negative_retry_count_is_not_one(self) -> None:
        with pytest.raises(ValidationError, match="graph_max_retries"):
            AppConfig.model_validate({"app_env": AppEnv.DEVELOPMENT, "graph_max_retries": -1})

    def test_the_sdks_own_retry_ceiling_is_refused_here_rather_than_at_startup(self) -> None:
        """Above its own ceiling `RetryHandlerOption.__init__` raises `MaxLimitExceeded.
        MaxRetries should not be more than $10`, from inside `create_graph_transport` inside
        `create_app`: `GRAPH_MAX_RETRIES=11` crash-loops the pod on a message naming no setting."""
        with pytest.raises(ValidationError, match="graph_max_retries"):
            AppConfig.model_validate(
                {
                    "app_env": AppEnv.DEVELOPMENT,
                    "graph_max_retries": RetryHandlerOption.MAX_MAX_RETRIES + 1,
                }
            )

    def test_the_ceiling_itself_is_accepted_and_the_transport_takes_it(self) -> None:
        """Guards the guard: a bound one below the SDK's would pass the test above."""
        config = AppConfig.model_validate(
            {
                "app_env": AppEnv.DEVELOPMENT,
                "graph_max_retries": RetryHandlerOption.MAX_MAX_RETRIES,
            }
        )

        assert config.graph_max_retries == RetryHandlerOption.MAX_MAX_RETRIES
        transport = create_graph_transport(
            GraphSettings(max_retries=config.graph_max_retries),
        )
        assert transport is not None


class TestTheSessionIdleTimeout:
    def test_the_default_is_an_hour(self) -> None:
        assert AppConfig(app_env=AppEnv.DEVELOPMENT).session_idle_timeout_seconds == 3600.0

    def test_an_operator_sets_it_from_the_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("APP_ENV", "development")
        monkeypatch.setenv("SESSION_IDLE_TIMEOUT_SECONDS", "7200")

        assert AppConfig().session_idle_timeout_seconds == 7200.0

    @pytest.mark.parametrize("value", [0, -1, math.inf, math.nan])
    def test_only_a_positive_finite_timeout_is_accepted(self, value: float) -> None:
        with pytest.raises(ValidationError, match="session_idle_timeout_seconds"):
            AppConfig.model_validate(
                {"app_env": AppEnv.DEVELOPMENT, "session_idle_timeout_seconds": value}
            )


class TestCaseInsensitiveEnumFields:
    """Pydantic's `StrEnum` coercion is case-sensitive, but `APP_ENV=Production` is what operators
    reach for. `LOG_LEVEL` is read by `mcp_configs.LoggingSettings`, which takes either case."""

    def test_app_env_accepts_mixed_case(self) -> None:
        config = AppConfig.model_validate(
            {"app_env": "Production", "public_base_url": "https://office-365-mcp.example"}
        )

        assert config.app_env == AppEnv.PRODUCTION


class _FakeEntra:
    def get_token(self, *_scopes: str) -> AccessToken:
        return AccessToken("dummy-token", 0)


class TestDatabaseConfigWorkloadIdentity:
    async def test_logs_in_with_an_entra_token_and_verified_tls(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.delenv("DB_URL", raising=False)
        for name, value in {
            "DATABASE_AUTH_MODE": "workload_identity",
            "POSTGRESQL_HOST": "db.example.com",
            "POSTGRESQL_DATABASE": "office-365-mcp",
            "POSTGRESQL_USERNAME": "id-office-365-mcp",
            "POSTGRESQL_SSL_MODE": "verify-full",
        }.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(azure.identity, "WorkloadIdentityCredential", _FakeEntra)

        config = DatabaseConfig()

        assert (
            config.driver_dsn == "postgresql://id-office-365-mcp@db.example.com:5432/office-365-mcp"
        )
        assert config.passwords() == ()
        password = config.connect_args.get("password")
        assert password is not None
        assert await password() == "dummy-token"
        tls = config.connect_args.get("ssl")
        assert isinstance(tls, ssl.SSLContext)
        assert tls.check_hostname

    def test_refuses_a_password_url_beside_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DATABASE_AUTH_MODE", "workload_identity")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db:5432/office")

        with pytest.raises(ValidationError, match="takes no DB_URL") as refusal:
            DatabaseConfig()

        assert "user:pass" not in str(refusal.value)

    def test_reads_the_mode_from_db_auth_mode_too(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DB_AUTH_MODE", "workload_identity")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db:5432/office")

        with pytest.raises(ValidationError, match="takes no DB_URL"):
            DatabaseConfig()


class TestDatabaseConfigDriverDsn:
    @pytest.mark.usefixtures("_sslroot")
    def test_db_url_is_rewritten_the_same_way_asyncpg_dsn_rewrites_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.setenv("DB_URL", "postgres://user:pass@db:5432/office?sslmode=verify")

        config = DatabaseConfig()

        assert config.driver_dsn == "postgresql://user:pass@db:5432/office?sslmode=verify-full"
        assert _asyncpg_parses(config.driver_dsn)

    def test_accepts_the_database_url_alias_the_base_helm_chart_injects(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("DB_URL", raising=False)
        monkeypatch.setenv(
            "DATABASE_URL",
            "postgresql://user:pass@db:5432/office?sslmode=verify-full",
        )

        config = DatabaseConfig()

        assert config.driver_dsn == "postgresql://user:pass@db:5432/office?sslmode=verify-full"

    def test_builds_a_dsn_from_discrete_fields(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # DATABASE_URL needs no clearing: any discrete field makes `accept_database_url` skip it.
        monkeypatch.delenv("DB_URL", raising=False)

        config = DatabaseConfig(
            host="db",
            port=5432,
            name="office",
            user="user",
            password="p@ss",
        )

        assert config.driver_dsn == "postgresql://user:p%40ss@db:5432/office"
        assert _asyncpg_parses(config.driver_dsn)

    def test_percent_encodes_every_reserved_character_in_an_assembled_password(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`@`, `:` and `%` are delimiters or escapes in userinfo; left raw, the DSN reparses
        with the wrong host, user or password."""
        monkeypatch.delenv("DB_URL", raising=False)

        config = DatabaseConfig(
            host="db", port=5432, name="office", user="user", password="p@:s%s/x"
        )

        assert config.driver_dsn == "postgresql://user:p%40%3As%25s%2Fx@db:5432/office"
        assert _asyncpg_parses(config.driver_dsn)

    def test_explicit_discrete_fields_beat_a_set_database_url(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("DB_URL", raising=False)
        monkeypatch.setenv("DATABASE_URL", "postgresql://envuser:envpass@envhost:5432/envdb")

        config = DatabaseConfig(
            host="explicit",
            port=5432,
            name="office",
            user="user",
            password="p@ss",
        )

        assert config.driver_dsn == "postgresql://user:p%40ss@explicit:5432/office"

    def test_an_explicit_url_argument_also_beats_the_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DATABASE_URL", "postgresql://envuser:envpass@envhost:5432/envdb")

        config = DatabaseConfig.model_validate({"url": "postgresql://u:p@explicit:5432/office"})

        assert config.driver_dsn == "postgresql://u:p@explicit:5432/office"

    def test_rejects_a_non_postgres_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.delenv("DB_URL", raising=False)

        with pytest.raises(ValidationError):
            DatabaseConfig.model_validate({"url": "mysql://user:pass@db:3306/office"})

    def test_missing_parts_list_all_absent_fields(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.delenv("DB_URL", raising=False)

        with pytest.raises(ValidationError, match="DB_HOST"):
            DatabaseConfig()


_SECRET = "Q~entraClientSecretValue123XYZ"

_PASSWORD = "Pa55word"

_CREDENTIAL_VARIABLES = (
    "DATABASE_URL",
    "DB_URL",
    "DB_HOST",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
    "ENTRA_TENANT_ID",
    "ENTRA_CLIENT_ID",
    "ENTRA_CLIENT_SECRET",
)


def _settings_classes(root: type[BaseSettings]) -> list[type[BaseSettings]]:
    return [
        found
        for subclass in root.__subclasses__()
        for found in (subclass, *_settings_classes(subclass))
    ]


def _shows_part_of(secret: str, text: str) -> bool:
    return any(secret[start : start + 8] in text for start in range(len(secret) - 7))


class TestAConfigurationErrorHidesTheInput:
    @pytest.mark.parametrize(
        ("settings", "environment", "secret", "reason"),
        [
            (
                EntraConfig,
                {
                    "ENTRA_TENANT_ID": "common",
                    "ENTRA_CLIENT_ID": _CLIENT_ID,
                    "ENTRA_CLIENT_SECRET": _SECRET,
                },
                _SECRET,
                "ENTRA_TENANT_ID must name one tenant",
            ),
            (
                DatabaseConfig,
                {"DB_URL": f"postgresql://u:{_PASSWORD}@db/d?sslmode=x"},
                _PASSWORD,
                "Unsupported sslmode='x'",
            ),
            (
                DatabaseConfig,
                {"DB_URL": f"postgresql://user:{_PASSWORD}@db:notaport/office"},
                _PASSWORD,
                "invalid port number",
            ),
            (
                DatabaseConfig,
                {"DB_HOST": "db", "DB_USER": "user", "DB_PASSWORD": _PASSWORD},
                _PASSWORD,
                "Missing required fields: DB_NAME",
            ),
        ],
        ids=["entra-authority", "db-sslmode", "db-port", "db-missing-part"],
    )
    def test_the_error_names_the_problem_and_holds_no_part_of_the_secret(
        self,
        settings: type[BaseSettings],
        environment: dict[str, str],
        secret: str,
        reason: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        for name in _CREDENTIAL_VARIABLES:
            monkeypatch.delenv(name, raising=False)
        for name, value in environment.items():
            monkeypatch.setenv(name, value)

        with pytest.raises(ValidationError) as raised:
            settings()

        assert reason in str(raised.value)
        assert not _shows_part_of(secret, str(raised.value)), str(raised.value)

    def test_every_settings_class_in_the_service_hides_its_input(self) -> None:
        _ = importlib.import_module("office_365_mcp.app")
        classes = [
            settings
            for settings in _settings_classes(BaseSettings)
            if settings.__module__.startswith("office_365_mcp.")
        ]
        exposed = [
            settings.__qualname__
            for settings in classes
            if settings.model_config.get("hide_input_in_errors") is not True
        ]

        assert classes
        assert not exposed, f"set hide_input_in_errors=True on {', '.join(exposed)}"


class TestTheDsnReachesARealPostgres:
    async def test_asyncpg_connects_on_the_dsn_the_config_produced(
        self, postgres_container: PostgresContainer
    ) -> None:
        url = postgres_container.get_connection_url().replace("+psycopg2", "")
        config = DatabaseConfig.model_validate({"url": url})

        assert await _select_one(config.driver_dsn) == 1

    async def test_the_postgres_short_form_reaches_the_same_server(
        self, postgres_container: PostgresContainer
    ) -> None:
        url = postgres_container.get_connection_url().replace("+psycopg2", "")

        for supplied in (url.replace("postgresql://", "postgres://", 1), url):
            config = DatabaseConfig.model_validate({"url": supplied})
            assert await _select_one(config.driver_dsn) == 1

    async def test_a_left_in_channel_binding_would_break_the_connection(
        self, postgres_container: PostgresContainer
    ) -> None:
        url = postgres_container.get_connection_url().replace("+psycopg2", "")
        raw = f"{url}?channel_binding=require"

        with pytest.raises(asyncpg.PostgresError):
            _ = await _select_one(raw)

        assert await _select_one(asyncpg_dsn(raw)) == 1


async def _select_one(dsn: str) -> object:
    connection = await _connect(dsn)
    try:
        return await connection.fetchval("SELECT 1")
    finally:
        await connection.close()
