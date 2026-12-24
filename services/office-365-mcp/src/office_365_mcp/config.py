import os
from enum import StrEnum
from importlib.metadata import version as pkg_version
from typing import Annotated, ClassVar, Self, cast
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit
from uuid import UUID

from kiota_http.middleware.options.retry_handler_option import RetryHandlerOption
from mcp_configs import AsyncpgConnectArgs, PostgresAuthMode, PostgresSettings
from pydantic import (
    AliasChoices,
    Field,
    HttpUrl,
    PostgresDsn,
    PrivateAttr,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PKG_VERSION = pkg_version("office-365-mcp")

_ASYNCPG_SSLMODES = frozenset({"disable", "allow", "prefer", "require", "verify-ca", "verify-full"})

_UNSUPPORTED_PARAMS = frozenset({"channel_binding"})


def asyncpg_dsn(url: str) -> str:
    parts = urlsplit(url)
    scheme = parts.scheme
    if scheme in ("postgres", "postgresql+asyncpg"):
        scheme = "postgresql"
    elif scheme != "postgresql":
        raise ValueError("DB_URL must be a PostgreSQL connection string (postgresql://...)")

    query = urlencode(
        [
            (key, _asyncpg_sslmode(value) if key == "sslmode" else value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key not in _UNSUPPORTED_PARAMS
        ]
    )
    return urlunsplit((scheme, parts.netloc, parts.path, query, parts.fragment))


def _asyncpg_sslmode(sslmode: str) -> str:
    if sslmode == "verify":
        return "verify-full"
    if sslmode not in _ASYNCPG_SSLMODES:
        raise ValueError(f"Unsupported sslmode={sslmode!r} in database URL")
    return sslmode


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    PRODUCTION = "production"
    TEST = "test"


_NON_PUBLIC_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0", "[::]"})


class ToolsPreset(StrEnum):
    TEAMS = "teams"
    TEAMS_CHAT = "teams-chat"
    TEAMS_MESSAGES = "teams-messages"
    TEAMS_CHANNELS = "teams-channels"
    TEAMS_TRANSCRIPTS = "teams-transcripts"
    TEAMS_CALL_TRANSCRIPTS = "teams-call-transcripts"
    TEAMS_RECORDINGS = "teams-recordings"
    TEAMS_MEETINGS = "teams-meetings"
    TEAMS_WRITE = "teams-write"
    TEAMS_WRITE_FILES = "teams-write-files"
    TEAMS_EDIT = "teams-edit"
    TEAMS_MEETINGS_WRITE = "teams-meetings-write"
    TEAMS_CHAT_ADMIN = "teams-chat-admin"
    TEAMS_FILES = "teams-files"
    TEAMS_SELF = "teams-self"
    OUTLOOK_READ = "outlook-read"
    OUTLOOK_MAILBOX = "outlook-mailbox"
    OUTLOOK_WRITE = "outlook-write"
    OUTLOOK_DELETE = "outlook-delete"
    OUTLOOK_SEND = "outlook-send"
    OUTLOOK_AUTOMATE = "outlook-automate"
    OUTLOOK_RULES = "outlook-rules"
    OUTLOOK_CALENDAR = "outlook-calendar"
    OUTLOOK_CALENDAR_WRITE = "outlook-calendar-write"
    OUTLOOK_CALENDAR_MANAGE = "outlook-calendar-manage"
    OUTLOOK_CALENDAR_DELEGATE = "outlook-calendar-delegate"
    OUTLOOK_CALENDAR_ROOMS = "outlook-calendar-rooms"
    OUTLOOK_GROUP_CALENDAR = "outlook-group-calendar"
    OUTLOOK_CONTACTS = "outlook-contacts"
    OUTLOOK_CONTACTS_WRITE = "outlook-contacts-write"
    OUTLOOK_TASKS = "outlook-tasks"
    OUTLOOK_TASKS_WRITE = "outlook-tasks-write"
    OUTLOOK_TASKS_DELETE = "outlook-tasks-delete"
    SHAREPOINT_SEARCH = "sharepoint-search"
    SHAREPOINT_READ = "sharepoint-read"
    SHAREPOINT_WRITE = "sharepoint-write"
    SHAREPOINT_SHARE = "sharepoint-share"
    SHAREPOINT_SITES = "sharepoint-sites"
    SHAREPOINT_LISTS = "sharepoint-lists"
    SHAREPOINT_LISTS_WRITE = "sharepoint-lists-write"
    SHAREPOINT_LISTS_DELETE = "sharepoint-lists-delete"
    ONENOTE_READ = "onenote-read"
    ONENOTE_WRITE = "onenote-write"
    ONENOTE_DELETE = "onenote-delete"


class AppConfig(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = SettingsConfigDict(hide_input_in_errors=True)

    app_env: AppEnv = AppEnv.PRODUCTION
    version: str = PKG_VERSION
    port: int = Field(default=9544, ge=0, le=65535)

    public_base_url: HttpUrl = HttpUrl("http://localhost:9544")

    admin_consent_redirect_uri: HttpUrl = HttpUrl(
        "https://www.unique.ai/setup/consent-completed/entra-id"
    )

    session_idle_timeout_seconds: float = Field(default=3600.0, gt=0, allow_inf_nan=False)

    graph_request_timeout_seconds: float = Field(default=30.0, gt=0)
    graph_connect_timeout_seconds: float = Field(default=10.0, gt=0)
    graph_max_retries: int = Field(default=3, ge=0, le=RetryHandlerOption.MAX_MAX_RETRIES)

    @field_validator("app_env", mode="before")
    @classmethod
    def _lowercase(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _reject_local_base_url_in_production(self) -> Self:
        if self.app_env != AppEnv.PRODUCTION:
            return self
        host = self.public_base_url.host
        assert host is not None, f"validated HttpUrl without a host: {self.public_base_url}"
        if host in _NON_PUBLIC_HOSTS:
            raise ValueError(
                "PUBLIC_BASE_URL must be this service's externally-reachable URL in "
                + f"{AppEnv.PRODUCTION} (got {self.public_base_url}). It is the OAuth issuer "
                + "clients are redirected to."
            )
        return self

    @model_validator(mode="after")
    def _reject_cleartext_base_url_in_production(self) -> Self:
        if self.app_env != AppEnv.PRODUCTION:
            return self
        if self.public_base_url.scheme != "https":
            raise ValueError(
                "PUBLIC_BASE_URL must use https in "
                + f"{AppEnv.PRODUCTION} (got {self.public_base_url}). The OAuth discovery, "
                + "authorize and token endpoints are published under it."
            )
        return self

    @property
    def issuer(self) -> str:
        return str(self.public_base_url).rstrip("/")


def _split_comma_list(value: str) -> tuple[str, ...]:
    return tuple(name.strip() for name in value.split(",") if name.strip())


class SurfaceConfig(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = SettingsConfigDict(hide_input_in_errors=True)

    tools_preset: Annotated[tuple[ToolsPreset, ...] | None, NoDecode] = None
    tools_enabled: Annotated[tuple[str, ...] | None, NoDecode] = None

    @field_validator("tools_enabled", mode="before")
    @classmethod
    def _split_the_list_an_operator_writes(cls, value: object) -> object:
        return _split_comma_list(value) if isinstance(value, str) else value

    @field_validator("tools_preset", mode="before")
    @classmethod
    def _split_and_name_the_preset_that_is_not_one(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        entries = tuple(entry.strip() for entry in value.split(","))
        names = tuple(entry for entry in entries if entry)
        if names and len(names) != len(entries):
            raise ValueError(
                "TOOLS_PRESET has an empty entry, from a stray comma. "
                + "Write the presets with one comma between each pair"
            )
        unknown = [name for name in names if name not in set(ToolsPreset)]
        if unknown:
            raise ValueError(
                f"TOOLS_PRESET names {', '.join(unknown)}, which is not a preset. "
                + f"The presets are: {', '.join(ToolsPreset)}"
            )
        return names

    @model_validator(mode="after")
    def _require_exactly_one_selection(self) -> Self:
        if self.tools_preset is not None and self.tools_enabled is not None:
            raise ValueError(
                "TOOLS_PRESET and TOOLS_ENABLED are alternatives and both are set: remove one. "
                + f"Keep TOOLS_PRESET={','.join(self.tools_preset)} for those named surfaces, "
                + "or keep TOOLS_ENABLED to name the tools yourself"
            )
        if self.tools_preset is not None and not self.tools_preset:
            raise ValueError(
                "TOOLS_PRESET is set but names no preset. Give it a comma-separated list of "
                + f"presets from: {', '.join(ToolsPreset)}"
            )
        if self.tools_enabled is not None and not self.tools_enabled:
            raise ValueError(
                "TOOLS_ENABLED is set but names no tool. Give it a comma-separated list of tool "
                + f"names, or set TOOLS_PRESET to one of: {', '.join(ToolsPreset)}"
            )
        if self.tools_preset is None and self.tools_enabled is None:
            raise ValueError(
                "this deployment has no tool surface: set TOOLS_PRESET to a comma-separated list "
                + f"of presets from {', '.join(ToolsPreset)}, or TOOLS_ENABLED to a "
                + "comma-separated list of tool names. There is deliberately no default, because "
                + "the tools enabled decide which delegated Graph permissions every user of this "
                + "connector consents to"
            )
        return self


ORGANIZATIONS = "organizations"

_PERSONAL_ACCOUNT_AUTHORITIES = frozenset({"common", "consumers"})

_NAMED_AUTHORITIES = _PERSONAL_ACCOUNT_AUTHORITIES | {ORGANIZATIONS}


def _tenant_guid(entry: str) -> str:
    """Entra writes `tid` as a lowercase, dashed GUID, and the allowlist is compared exactly."""
    try:
        return str(UUID(entry))
    except ValueError:
        raise ValueError(
            f"ENTRA_ALLOWED_TENANT_IDS lists {entry!r}, which is not a tenant GUID"
        ) from None


class EntraConfig(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = SettingsConfigDict(
        env_prefix="ENTRA_", hide_input_in_errors=True
    )

    tenant_id: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    client_secret: SecretStr = Field(min_length=1)
    allowed_tenant_ids: Annotated[frozenset[str], NoDecode] = Field(default_factory=frozenset)

    @field_validator("tenant_id", mode="before")
    @classmethod
    def _lowercase_a_named_authority(cls, value: object) -> object:
        if isinstance(value, str) and value.lower() in _NAMED_AUTHORITIES:
            return value.lower()
        return value

    @field_validator("allowed_tenant_ids", mode="before")
    @classmethod
    def _split_the_tenants_an_operator_writes(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return frozenset(_tenant_guid(entry) for entry in _split_comma_list(value))

    @model_validator(mode="after")
    def _reject_personal_account_authorities(self) -> Self:
        if self.tenant_id in _PERSONAL_ACCOUNT_AUTHORITIES:
            raise ValueError(
                f"ENTRA_TENANT_ID must name one tenant or be {ORGANIZATIONS!r}, not "
                + f"{self.tenant_id!r}: that authority admits personal Microsoft accounts, which "
                + "have no Microsoft 365 mailbox or Teams for any tool here to read"
            )
        return self

    @property
    def multi_tenant(self) -> bool:
        return self.tenant_id == ORGANIZATIONS


class DatabaseConfig(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = SettingsConfigDict(
        env_prefix="DB_", hide_input_in_errors=True
    )

    url: PostgresDsn | None = None
    host: str | None = None
    port: int = 5432
    name: str | None = None
    user: str | None = None
    password: str | None = None
    auth_mode: PostgresAuthMode = Field(
        default="password", validation_alias=AliasChoices("DATABASE_AUTH_MODE", "DB_AUTH_MODE")
    )
    _driver_dsn: str = PrivateAttr(default="")
    _connect_args: AsyncpgConnectArgs = PrivateAttr(default_factory=AsyncpgConnectArgs)

    @model_validator(mode="before")
    @classmethod
    def accept_database_url(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        values = cast("dict[str, object]", data)
        if values.get("url") is not None:
            return values
        if any(values.get(field) is not None for field in ("host", "name", "user", "password")):
            return values
        database_url = os.environ.get("DATABASE_URL")
        if database_url:
            return {**values, "url": database_url}
        return values

    @model_validator(mode="after")
    def _resolve_driver_dsn(self) -> Self:
        if self.auth_mode == "workload_identity":
            settings = PostgresSettings()
            self._driver_dsn = settings.connection_url.replace("+asyncpg", "", 1)
            self._connect_args = settings.connect_args
            return self

        if self.url is not None:
            self._driver_dsn = asyncpg_dsn(str(self.url))
            return self

        missing = [
            name
            for name, val in (
                ("DB_HOST", self.host),
                ("DB_NAME", self.name),
                ("DB_USER", self.user),
                ("DB_PASSWORD", self.password),
            )
            if val is None
        ]
        if missing:
            raise ValueError(f"DB_URL not set. Missing required fields: {', '.join(missing)}")

        assert self.user is not None and self.password is not None and self.name is not None, (
            "the missing-field check above must leave every discrete part set"
        )

        userinfo = f"{quote(self.user, safe='')}:{quote(self.password, safe='')}"
        database = quote(self.name, safe="")
        self._driver_dsn = f"postgresql://{userinfo}@{self.host}:{self.port}/{database}"
        return self

    def passwords(self) -> tuple[str, ...]:
        """Every password this configuration carries, which the logs redact: `DB_PASSWORD`, the
        URL's own, and a `password` query parameter of the URL."""
        url = urlsplit(str(self.url or ""))
        query = [value for name, value in parse_qsl(url.query) if name == "password"]
        candidates = (self.password, unquote(url.password) if url.password else None, *query)
        return tuple(password for password in candidates if password)

    @property
    def driver_dsn(self) -> str:
        return self._driver_dsn

    @property
    def connect_args(self) -> AsyncpgConnectArgs:
        return self._connect_args
