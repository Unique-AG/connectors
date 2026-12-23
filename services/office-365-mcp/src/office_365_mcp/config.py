from enum import StrEnum
from importlib.metadata import version as pkg_version
from typing import Annotated, ClassVar, Self
from uuid import UUID

from kiota_http.middleware.options.retry_handler_option import RetryHandlerOption
from mcp_configs import PostgresSettings
from pydantic import (
    Field,
    HttpUrl,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PKG_VERSION = pkg_version("office-365-mcp")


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


class DatabaseConfig(PostgresSettings):
    """The Postgres the OAuth state is stored in."""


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
