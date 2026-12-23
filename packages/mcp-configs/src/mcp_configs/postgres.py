import ssl
from pathlib import Path
from typing import ClassVar, Literal, Self, TypedDict, cast, get_args
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

from pydantic import (
    AliasChoices,
    Field,
    PostgresDsn,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic_settings.sources import DotenvType

from mcp_configs.config import shared_config
from mcp_configs.hosts import url_host

SslMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify", "verify-full"]
# SQLAlchemy passes each URL parameter to asyncpg.connect as a string keyword argument, so only
# these stay in the URL. `sslmode`, `sslrootcert` and `application_name` reach it through
# `connect_args`, and every other libpq parameter is dropped.
_ASYNCPG_URL_PARAMETERS = frozenset(
    {
        "command_timeout",
        "gsslib",
        "host",
        "krbsrvname",
        "passfile",
        "password",
        "port",
        "prepared_statement_cache_size",
        "service",
        "servicefile",
        "target_session_attrs",
    }
)
_URL_ALIASES = ("url", "DB_URL", "DATABASE_URL")
_NOT_CONFIGURED = "postgres_not_configured"
_DSN = TypeAdapter(PostgresDsn)


class AsyncpgConnectArgs(TypedDict, total=False):
    ssl: ssl.SSLContext | Literal["disable", "allow", "prefer"]
    server_settings: dict[str, str]


def _postgres_url(user: str, password: str, host: str, port: int | str, name: str) -> str:
    credentials = f"{quote(user, safe='')}:{quote(password, safe='')}"
    authority = f"{url_host(host)}:{port}" if port else url_host(host)
    return f"postgresql://{credentials}@{authority}/{quote(name, safe='')}"


class _ChartParts(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("POSTGRESQL_")

    host: str = ""
    port: str = ""
    database: str = ""
    username: str = ""
    password: str = Field(default="", repr=False)
    ssl_mode: str = ""


def _url_from_chart_parts(url: object) -> str | None:
    """The encoded URL from the chart's `POSTGRESQL_*` parts; None if `url` is an explicit one."""
    chart = _ChartParts(_env_file=None)  # pyright: ignore[reportCallIssue]
    # Compare raw values, as the chart composes them; strip secret line breaks only afterwards.
    raw = cast(dict[str, str], chart.model_dump())
    composed = (
        "postgresql://{username}:{password}@{host}:{port}/{database}?sslmode={ssl_mode}"
    ).format_map(raw)
    if url and url != composed:
        return None
    parts = {key: value.strip("\r\n") for key, value in raw.items()}
    if not all(parts[key] for key in ("host", "database", "username", "password")):
        return None
    built = _postgres_url(
        parts["username"], parts["password"], parts["host"], parts["port"], parts["database"]
    )
    return f"{built}?{urlencode({'sslmode': parts['ssl_mode']})}" if parts["ssl_mode"] else built


class PostgresSettings(BaseSettings):
    """A Postgres connection for SQLAlchemy with asyncpg, from a URL or the discrete fields."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("DB_")

    url: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("DB_URL", "DATABASE_URL")
    )
    host: str | None = None
    port: int = Field(default=5432, ge=1, le=65535)
    name: str | None = None
    user: str | None = None
    password: SecretStr | None = None
    ssl_mode: SslMode | None = Field(
        default=None, validation_alias=AliasChoices("PG_DATABASE_SSL_MODE", "DB_SSL_MODE")
    )
    # The chart mounts the CloudNativePG CA here when the cluster has one. Without the file, the
    # system trust store verifies the server, as a managed Postgres needs.
    ssl_root_cert: Path | None = None
    pool_size: int = Field(default=5, ge=1)
    max_overflow: int = Field(default=10, ge=0)

    @model_validator(mode="before")
    @classmethod
    def _resolve_url(cls, data: object) -> object:
        """Takes the URL from the chart's parts. With a URL the port is unused and cannot fail the
        settings: Kubernetes sets `DB_PORT=tcp://<ip>:5432` for a Service named `db`."""
        if not isinstance(data, dict):
            return data
        values = cast(dict[str, object], data)
        # pydantic-settings passes `DATABASE_URL` under `DB_URL`: only the value tells them apart.
        alias = next((alias for alias in _URL_ALIASES if values.get(alias)), "DB_URL")
        url = values.get(alias)
        has_fields = any(values.get(field) for field in ("host", "name", "user", "password"))
        if (url or not has_fields) and (chart_url := _url_from_chart_parts(url)) is not None:
            values = {**values, alias: chart_url}
        if has_fields and not values.get(alias):
            return values
        return {key: value for key, value in values.items() if key != "port"}

    @field_validator("ssl_mode", mode="before")
    @classmethod
    def _lowercase(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _url_or_fields(self) -> Self:
        if self.url is not None:
            raw = self.url.get_secret_value()
            if not raw.lower().startswith("postgres"):
                raise ValueError("DB_URL must be a PostgreSQL connection string (postgresql://...)")
            try:
                # Encodes a raw "@", "[" or "]" in the password, which the driver would misread.
                self.url = SecretStr(str(_DSN.validate_python(raw)))
            except ValidationError:
                # The parser's message can quote a piece of a badly encoded password.
                raise ValueError("DB_URL is not a valid PostgreSQL URL") from None
            parts = urlsplit(self.url.get_secret_value())
            sslmode = dict(parse_qsl(parts.query)).get("sslmode")
            if sslmode is not None and sslmode not in get_args(SslMode):
                raise ValueError(
                    f"Unsupported sslmode in DB_URL, expected one of {', '.join(get_args(SslMode))}"
                )
            return self
        fields = {"DB_HOST": self.host, "DB_NAME": self.name, "DB_USER": self.user}
        missing = [name for name, value in fields.items() if not value]
        if self.password is None:
            missing.append("DB_PASSWORD")
        # A lone POSTGRESQL_PORT is Kubernetes' link to a Service named `postgresql`.
        chart = _ChartParts(_env_file=None)  # pyright: ignore[reportCallIssue]
        if len(missing) == 4 and not any(chart.model_dump(exclude={"port"}).values()):
            raise PydanticCustomError(
                _NOT_CONFIGURED,
                "DB_URL not set; missing required fields: DB_HOST, DB_NAME, DB_USER, DB_PASSWORD",
            )
        if missing:
            raise ValueError(f"DB_URL not set; missing required fields: {', '.join(missing)}")
        return self

    @classmethod
    def from_env_if_configured(cls, env_file: DotenvType | None = ".env") -> Self | None:
        """None when the environment names no database at all; a partial one still raises."""
        try:
            return cls(_env_file=env_file)  # pyright: ignore[reportCallIssue]
        except ValidationError as error:
            if [detail["type"] for detail in error.errors()] == [_NOT_CONFIGURED]:
                return None
            raise

    @property
    def dsn(self) -> str:
        """The URL for asyncpg itself, as FastMCP's `PostgreSQLStore` takes it. TLS comes from
        the URL alone: `ssl_mode` and `ssl_root_cert` are not applied."""
        if self.url is None:
            return self._raw_url
        parts = urlsplit(self._raw_url)
        query = [
            (key, "verify-full" if (key, value) == ("sslmode", "verify") else value)
            for key, value in parse_qsl(parts.query)
            if key != "channel_binding"
        ]
        return urlunsplit(parts._replace(scheme="postgresql", query=urlencode(query)))

    def passwords(self) -> tuple[str, ...]:
        """Every password the connection carries, decoded, for log redaction."""
        # Not `_raw_url`: a discrete password must be redacted even with a host no URL can hold.
        parts = urlsplit(self.url.get_secret_value() if self.url else "")
        candidates = (
            self.password.get_secret_value() if self.password else None,
            unquote(parts.password) if parts.password else None,
            *(value for key, value in parse_qsl(parts.query) if key == "password"),
        )
        return tuple(password for password in candidates if password)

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
        return args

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
        assert self.host and self.name and self.user and self.password, (
            "validated in _url_or_fields"
        )
        return _postgres_url(
            self.user, self.password.get_secret_value(), self.host, self.port, self.name
        )

    @property
    def _sslmode(self) -> SslMode | None:
        in_url = self._url_parameter("sslmode")
        return self.ssl_mode if in_url is None else cast(SslMode, in_url)

    def _url_parameter(self, key: str) -> str | None:
        return dict(parse_qsl(urlsplit(self._raw_url).query)).get(key)
