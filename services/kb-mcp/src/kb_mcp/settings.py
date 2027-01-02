"""All configuration for kb-mcp.

If it reads the environment, it is declared in this file. No exceptions.
"""

from functools import cached_property, lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import unquote

from fastmcp.server.server import Transport
from mcp_configs import (
    AsyncpgConnectArgs,
    PostgresAuthMode,
    PostgresSettings,
)
from pydantic import (
    Field,
    HttpUrl,
    PostgresDsn,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from unique_mcp.util.find_env_file import find_env_file

# main.py also loads this into the process env for libraries that bypass Settings.
ENV_FILE: Path | None = find_env_file(filenames=["kb_mcp.env", ".env"], required=False)

KNOWN_MCP_TOOLS = frozenset(
    {"search", "content_tree", "read_file", "content_metadata", "upload_file"}
)
# upload_file writes to the knowledge base, so a deployment has to name it.
DEFAULT_MCP_TOOLS = KNOWN_MCP_TOOLS - {"upload_file"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Env vars win over the file, unlike load_dotenv(override=True).
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        frozen=True,
        extra="ignore",
    )

    # ── Server ──
    public_base_url: HttpUrl | None = Field(
        default=None, validation_alias="UNIQUE_MCP_PUBLIC_BASE_URL"
    )
    local_base_url: HttpUrl = Field(
        default=HttpUrl("http://localhost:9548"),
        validation_alias="UNIQUE_MCP_LOCAL_BASE_URL",
    )
    frontend_base_url: HttpUrl | None = Field(
        default=None,
        description=(
            "Unique web app origin used to build knowledge-upload deep links "
            "for clients other than Unique AI, e.g. https://<tenant>.unique.app. "
            "When unset, a file with an external page cites that page's URL, "
            "any other file unique://content/{id}."
        ),
        validation_alias="UNIQUE_MCP_FRONTEND_BASE_URL",
    )

    # ── Zitadel ──
    zitadel_base_url: str
    zitadel_client_id: str
    # Local secret for FastMCP's own downstream JWTs (never sent to Zitadel).
    # Generate with: openssl rand -hex 32
    zitadel_jwt_signing_key: SecretStr = Field(
        validation_alias="ZITADEL_JWT_SIGNING_KEY", min_length=32
    )

    # ── Unique API ──
    # unique_toolkit reads it itself; declared here so logging redacts it.
    unique_app_key: SecretStr | None = Field(
        default=None, validation_alias="UNIQUE_APP_KEY"
    )

    # ── OAuth storage (see auth/storage.py) ──
    database_url: PostgresDsn | None = Field(default=None)
    # workload_identity logs in with an Entra token and the chart's POSTGRESQL_* parts.
    database_auth_mode: PostgresAuthMode = Field(default="password")
    # Raw hex (openssl rand -hex 32) — auth/storage.py derives the Fernet
    # key kb-mcp actually needs from these bytes.
    encryption_key: SecretStr | None = Field(default=None, min_length=64, max_length=64)
    allow_ephemeral_oauth_storage: bool = Field(
        default=False,
        description=("DEV ONLY. Per-pod storage that loses all sessions on restart."),
    )

    # ── Folder-walk cache (shared by content_tree and content_metadata) ──
    tree_cache_ttl_seconds: int = Field(
        default=600,
        ge=1,
        description="Seconds a cached ContentTree stays valid.",
        validation_alias="KB_MCP_TREE_CACHE_TTL_SECONDS",
    )
    # TODO [proschu2/ean]: shared across callers and keyed by folder scope, so
    # one caller browsing many folders evicts others. Sizing needs real numbers.
    tree_cache_max_entries: int = Field(
        default=24,
        description=(
            "Max cached ContentTree entries, across all callers. One entry per "
            "company+user+folder scope, so a caller browsing several folders "
            "holds several."
        ),
        validation_alias="KB_MCP_TREE_CACHE_MAX_ENTRIES",
    )

    # ── Folder-walk wait (not a toolkit cache key) ──
    walk_timeout_seconds: float = Field(
        default=30.0,
        ge=0,
        description=(
            "Default seconds content_tree and content_metadata wait before "
            "returning a partial result. The walk keeps running; a follow-up "
            "call is usually instant."
        ),
        validation_alias="KB_MCP_WALK_TIMEOUT_SECONDS",
    )
    walk_max_timeout_seconds: float = Field(
        default=45.0,
        ge=0,
        description=(
            "Ceiling on the content_tree and content_metadata timeout. Must "
            "stay below the MCP client's own budget (~60s) or an LLM-supplied "
            "value silently disables the partial-result guarantee."
        ),
        validation_alias="KB_MCP_WALK_MAX_TIMEOUT_SECONDS",
    )

    # ── Search scope lookups ──
    scope_lookup_concurrency: int = Field(
        default=8, ge=1, validation_alias="KB_MCP_SEARCH_SCOPE_LOOKUP_CONCURRENCY"
    )

    # ── Outbound HTTP pool (see http_client.py) ──
    http_max_connections: int = Field(
        default=100,
        ge=1,
        description="Maximum number of outbound HTTP connections.",
        validation_alias="KB_MCP_HTTP_MAX_CONNECTIONS",
    )
    http_max_keepalive_connections: int = Field(
        default=20,
        ge=1,
        description=(
            "Idle sockets kept in the pool. Must be set on Limits; omitting "
            "it keeps max_connections idle. Does not bound in-flight connections."
        ),
        validation_alias="KB_MCP_HTTP_MAX_KEEPALIVE_CONNECTIONS",
    )
    http_pool_timeout_seconds: float = Field(
        default=60.0,
        gt=0,
        description=(
            "Bounds waiting for a free connection only, not request duration. "
            "Long-running calls hold a connection; they never queue."
        ),
        validation_alias="KB_MCP_HTTP_POOL_TIMEOUT_SECONDS",
    )

    # ── File upload (upload_file) ──
    file_stream_url: HttpUrl | None = Field(
        default=None,
        description=(
            "node-ingestion's file stream route. Upload links must match it exactly. "
            "Required when upload_file is enabled."
        ),
        validation_alias="KB_MCP_FILE_STREAM_URL",
    )

    # ── MCP tool allowlist ──
    enabled_tools: Annotated[frozenset[str], NoDecode] = Field(
        default=DEFAULT_MCP_TOOLS,
        description=(
            "Comma-separated tool names advertised on /mcp. Unset = all but upload_file. "
            "Search-only ship: search,read_file (keep read_file so hits "
            "can still be opened). Restart required."
        ),
        validation_alias="KB_MCP_ENABLED_TOOLS",
    )

    @field_validator("enabled_tools", mode="before")
    @classmethod
    def _parse_enabled_tools(cls, value: object) -> frozenset[str]:
        if value is None or value == "":
            return DEFAULT_MCP_TOOLS
        if isinstance(value, (frozenset, set, list, tuple)):
            names = {str(item).strip() for item in value if str(item).strip()}
        else:
            names = {part.strip() for part in str(value).split(",") if part.strip()}
        if not names:
            raise ValueError(
                "KB_MCP_ENABLED_TOOLS is empty. Known tools: "
                + ", ".join(sorted(KNOWN_MCP_TOOLS))
            )
        unknown = names - KNOWN_MCP_TOOLS
        if unknown:
            raise ValueError(
                "Unknown tool(s) in KB_MCP_ENABLED_TOOLS: "
                + ", ".join(sorted(unknown))
                + ". Known: "
                + ", ".join(sorted(KNOWN_MCP_TOOLS))
            )
        return frozenset(names)

    @field_validator("file_stream_url", mode="before")
    @classmethod
    def _empty_url_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    @model_validator(mode="after")
    def _upload_needs_stream_url(self) -> Settings:
        if "upload_file" in self.enabled_tools and self.file_stream_url is None:
            raise ValueError("Set KB_MCP_FILE_STREAM_URL to enable upload_file.")
        return self

    def secret_values(self) -> tuple[str, ...]:
        """Every configured secret, with the database password URL-decoded. asyncpg reads the
        password from either the URL's userinfo or its `password` query parameter."""
        keys = (self.zitadel_jwt_signing_key, self.encryption_key, self.unique_app_key)
        hosts = self.database_url.hosts() if self.database_url else []
        query = self.database_url.query_params() if self.database_url else []
        return (
            *(key.get_secret_value() for key in keys if key is not None),
            *(unquote(host["password"]) for host in hosts if host["password"]),
            *(value for name, value in query if name == "password" and value),
        )

    @cached_property
    def _entra_database(self) -> PostgresSettings | None:
        if self.database_auth_mode == "password":
            return None
        return PostgresSettings()

    @property
    def database_dsn(self) -> str | None:
        if self._entra_database is not None:
            return self._entra_database.connection_url.replace("+asyncpg", "", 1)
        return str(self.database_url) if self.database_url else None

    @property
    def database_connect_args(self) -> AsyncpgConnectArgs:
        return self._entra_database.connect_args if self._entra_database else {}

    def disabled_tool_names(self) -> frozenset[str]:
        return KNOWN_MCP_TOOLS - self.enabled_tools

    @property
    def base_url(self) -> HttpUrl:
        return self.public_base_url or self.local_base_url

    @property
    def transport_scheme(self) -> Transport:
        url = self.base_url
        match url.scheme:
            case "http":
                return "http"
            case "https":
                return "http"
            case "sse":
                return "sse"
            case "streamable-http":
                return "streamable-http"
            case _:
                raise ValueError(f"Invalid scheme: {url.scheme}")

    def frontend_base_url_str(self) -> str | None:
        if self.frontend_base_url is None:
            return None
        return str(self.frontend_base_url).rstrip("/")

    def clamped_walk_timeout(self, requested: float | None) -> float:
        """Seconds a folder-walk tool waits, bounded by the configured ceiling."""
        raw = self.walk_timeout_seconds if requested is None else requested
        return min(max(0.0, raw), self.walk_max_timeout_seconds)

    @model_validator(mode="after")
    def _walk_timeout_is_within_max(self) -> Settings:
        if self.walk_timeout_seconds > self.walk_max_timeout_seconds:
            raise ValueError(
                "KB_MCP_WALK_TIMEOUT_SECONDS must not exceed "
                "KB_MCP_WALK_MAX_TIMEOUT_SECONDS"
            )
        return self

    @model_validator(mode="after")
    def _storage_must_be_durable(self) -> Settings:
        durable = bool(self.database_dsn and self.encryption_key)
        half = bool(self.database_dsn) ^ bool(self.encryption_key)
        if half:
            raise ValueError(
                "OAuth storage is half-configured: set BOTH a database login "
                "(DATABASE_URL, or DATABASE_AUTH_MODE=workload_identity) and "
                "ENCRYPTION_KEY, or neither (with "
                "ALLOW_EPHEMERAL_OAUTH_STORAGE=true for local dev)."
            )
        if durable and self.allow_ephemeral_oauth_storage:
            # Otherwise build_storage() would ignore Postgres and write to /tmp.
            raise ValueError(
                "Refuse ALLOW_EPHEMERAL_OAUTH_STORAGE when DATABASE_URL and "
                "ENCRYPTION_KEY are set — pick durable or ephemeral, not both."
            )
        if durable:
            assert self.encryption_key is not None
            try:
                bytes.fromhex(self.encryption_key.get_secret_value())
            except ValueError as exc:
                raise ValueError(
                    "ENCRYPTION_KEY is the right length but not valid hex. "
                    "Generate one with: openssl rand -hex 32"
                ) from exc
            return self
        if self.allow_ephemeral_oauth_storage:
            return self
        raise ValueError(
            "OAuth storage is not durable: set DATABASE_URL + ENCRYPTION_KEY, "
            "or set ALLOW_EPHEMERAL_OAUTH_STORAGE=true for local dev. "
            "Ephemeral storage logs out every user on pod restart."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]
