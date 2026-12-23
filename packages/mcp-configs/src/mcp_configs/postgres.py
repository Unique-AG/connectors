import asyncio
import ssl
from collections.abc import Awaitable, Callable
from functools import cached_property
from pathlib import Path
from typing import ClassVar, Literal, Self, TypedDict, cast, get_args
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from mcp_configs.config import shared_config
from mcp_configs.hosts import url_host

SslMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify", "verify-full"]
# SQLAlchemy passes each URL parameter to asyncpg.connect as a string keyword argument, so only
# these stay in the URL. `sslmode`, `sslrootcert` and `application_name` reach it through
# `connect_args`, and every other libpq parameter is dropped.
_ASYNCPG_URL_PARAMETERS = frozenset(
    {
        "gsslib",
        "krbsrvname",
        "passfile",
        "prepared_statement_cache_size",
        "service",
        "servicefile",
        "target_session_attrs",
    }
)
_URL_ALIASES = ("url", "DB_URL", "DATABASE_URL")
_PORT_ALIASES = ("port", "DB_PORT", "POSTGRESQL_PORT")
_AZURE_POSTGRES_SCOPE = "https://ossrdbms-aad.database.windows.net/.default"

PostgresAuthMode = Literal["password", "workload_identity"]


class AsyncpgConnectArgs(TypedDict, total=False):
    password: Callable[[], Awaitable[str]]
    ssl: ssl.SSLContext | Literal["disable", "allow", "prefer"]
    server_settings: dict[str, str]


class PostgresSettings(BaseSettings):
    """A Postgres connection for SQLAlchemy with asyncpg.

    Either a URL or the discrete fields. The base Helm chart injects `DATABASE_URL`, and
    `PG_DATABASE_SSL_MODE` beside it because a CloudNativePG URL carries no `sslmode`. An
    `sslmode` or `sslrootcert` in the URL wins over the setting beside it.

    With `DATABASE_AUTH_MODE=workload_identity` the chart injects the discrete fields as
    `POSTGRESQL_*`, and `connect_args` gives asyncpg a Microsoft Entra token as the password of
    each new connection. It needs the `workload-identity` extra.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("DB_")

    url: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("DB_URL", "DATABASE_URL")
    )
    auth_mode: PostgresAuthMode = Field(
        default="password", validation_alias=AliasChoices("DATABASE_AUTH_MODE", "DB_AUTH_MODE")
    )
    host: str | None = Field(
        default=None, validation_alias=AliasChoices("DB_HOST", "POSTGRESQL_HOST")
    )
    port: int = Field(
        default=5432,
        ge=1,
        le=65535,
        validation_alias=AliasChoices("DB_PORT", "POSTGRESQL_PORT"),
    )
    name: str | None = Field(
        default=None, validation_alias=AliasChoices("DB_NAME", "POSTGRESQL_DATABASE")
    )
    user: str | None = Field(
        default=None, validation_alias=AliasChoices("DB_USER", "POSTGRESQL_USERNAME")
    )
    password: SecretStr | None = None
    ssl_mode: SslMode | None = Field(
        default=None,
        validation_alias=AliasChoices("PG_DATABASE_SSL_MODE", "DB_SSL_MODE", "POSTGRESQL_SSL_MODE"),
    )
    # The chart mounts the CloudNativePG CA here when the cluster has one. Without the file, the
    # system trust store verifies the server, as a managed Postgres needs.
    ssl_root_cert: Path | None = None
    pool_size: int = Field(default=5, ge=1)
    max_overflow: int = Field(default=10, ge=0)

    @model_validator(mode="before")
    @classmethod
    def _port_only_without_url(cls, data: object) -> object:
        """Kubernetes sets `DB_PORT=tcp://<ip>:5432` for a Service named `db`. With a URL the port
        is unused, so it cannot fail the settings."""
        if not isinstance(data, dict):
            return data
        values = cast(dict[str, object], data)
        if not any(values.get(alias) for alias in _URL_ALIASES):
            return values
        return {key: value for key, value in values.items() if key not in _PORT_ALIASES}

    @field_validator("ssl_mode", mode="before")
    @classmethod
    def _lowercase(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _url_or_fields(self) -> Self:
        if self.auth_mode == "workload_identity":
            if self.url is not None or self.password is not None:
                raise ValueError(
                    "DATABASE_AUTH_MODE=workload_identity takes no DB_URL and no DB_PASSWORD"
                )
            if self.ssl_mode not in (None, "verify", "verify-full"):
                raise ValueError(
                    "DATABASE_AUTH_MODE=workload_identity needs the TLS mode verify or verify-full"
                )
        if self.url is not None:
            parts = urlsplit(self.url.get_secret_value())
            if not parts.scheme.startswith("postgres"):
                raise ValueError("DB_URL must be a PostgreSQL connection string (postgresql://...)")
            sslmode = dict(parse_qsl(parts.query)).get("sslmode")
            if sslmode is not None and sslmode not in get_args(SslMode):
                raise ValueError(
                    f"Unsupported sslmode in DB_URL, expected one of {', '.join(get_args(SslMode))}"
                )
            return self
        fields = {"DB_HOST": self.host, "DB_NAME": self.name, "DB_USER": self.user}
        missing = [name for name, value in fields.items() if not value]
        if self.password is None and self.auth_mode == "password":
            missing.append("DB_PASSWORD")
        if missing:
            raise ValueError(f"DB_URL not set; missing required fields: {', '.join(missing)}")
        return self

    @property
    def connection_url(self) -> str:
        """The URL for `create_async_engine`, with only the parameters asyncpg accepts."""
        parts = urlsplit(self._raw_url)
        query = [
            (key, value) for key, value in parse_qsl(parts.query) if key in _ASYNCPG_URL_PARAMETERS
        ]
        return urlunsplit(parts._replace(scheme="postgresql+asyncpg", query=urlencode(query)))

    @property
    def connect_args(self) -> AsyncpgConnectArgs:
        args: AsyncpgConnectArgs = {}
        if (application_name := self._url_parameter("application_name")) is not None:
            args["server_settings"] = {"application_name": application_name}
        if (tls := self._tls) is not None:
            args["ssl"] = tls
        if self.auth_mode == "workload_identity":
            args["password"] = self._entra_token
        return args

    @cached_property
    def _entra_token(self) -> Callable[[], Awaitable[str]]:
        from azure.identity import WorkloadIdentityCredential

        credential = WorkloadIdentityCredential()

        async def token() -> str:
            return (await asyncio.to_thread(credential.get_token, _AZURE_POSTGRES_SCOPE)).token

        return token

    @property
    def _tls(self) -> ssl.SSLContext | Literal["disable", "allow", "prefer"] | None:
        sslmode = self._sslmode
        if sslmode is None:
            return None
        in_url = self._url_parameter("sslrootcert")
        root_cert = Path(in_url) if in_url is not None else self.ssl_root_cert
        cafile = str(root_cert) if root_cert and root_cert.is_file() else None
        match sslmode:
            # asyncpg takes libpq's mode names, and only a name lets "allow" and "prefer" fall
            # back to plain text: an SSLContext makes TLS mandatory.
            case "disable" | "allow" | "prefer":
                return sslmode
            # As libpq does, "require" verifies the certificate once a root certificate is there.
            case "require" if cafile is None:
                context = ssl.create_default_context()
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                return context
            case "require" | "verify-ca":
                context = ssl.create_default_context(cafile=cafile)
                context.check_hostname = False
                return context
            case "verify" | "verify-full":
                return ssl.create_default_context(cafile=cafile)

    @property
    def _raw_url(self) -> str:
        if self.url is not None:
            return self.url.get_secret_value()
        assert self.host and self.name and self.user, "validated in _url_or_fields"
        credentials = quote(self.user, safe="")
        if self.password is not None:
            credentials += f":{quote(self.password.get_secret_value(), safe='')}"
        host = url_host(self.host)
        return f"postgresql://{credentials}@{host}:{self.port}/{quote(self.name, safe='')}"

    @property
    def _sslmode(self) -> SslMode | None:
        if self.auth_mode == "workload_identity":
            return self.ssl_mode or "verify"
        in_url = self._url_parameter("sslmode")
        return self.ssl_mode if in_url is None else cast(SslMode, in_url)

    def _url_parameter(self, key: str) -> str | None:
        return dict(parse_qsl(urlsplit(self._raw_url).query)).get(key)
