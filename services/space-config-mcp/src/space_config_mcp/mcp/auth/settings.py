from typing import ClassVar

from mcp_configs import PostgresSettings
from mcp_configs import shared_config
from mcp_configs.hosts import LOCAL_HOSTS
from pydantic import AnyHttpUrl
from pydantic import Field
from pydantic import field_validator
from pydantic import HttpUrl
from pydantic import model_validator
from pydantic import SecretStr
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class AuthSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config()

    public_base_url: HttpUrl = Field(validation_alias="UNIQUE_MCP_PUBLIC_BASE_URL")
    zitadel_base_url: AnyHttpUrl = Field(validation_alias="ZITADEL_BASE_URL")
    zitadel_client_id: str = Field(validation_alias="ZITADEL_CLIENT_ID")
    zitadel_jwt_signing_key: SecretStr = Field(
        validation_alias="ZITADEL_JWT_SIGNING_KEY", min_length=32
    )
    database: PostgresSettings | None = Field(
        default_factory=lambda: PostgresSettings.from_env_if_configured(
            AuthSettings.model_config.get("env_file")
        )
    )
    encryption_key: SecretStr | None = Field(default=None, min_length=64, max_length=64)
    allow_ephemeral_oauth_storage: bool = Field(default=False)

    @field_validator("database", mode="before")
    @classmethod
    def _ignore_database_variable(cls, value: object) -> object:
        """The field's name makes pydantic read `DATABASE`, which names no connection."""
        if not isinstance(value, str):
            return value
        return PostgresSettings.from_env_if_configured(cls.model_config.get("env_file"))

    @model_validator(mode="after")
    def _zitadel_over_https_unless_local(self) -> AuthSettings:
        """What ZitadelSettings checks too, said here so the error names the variable."""
        url = self.zitadel_base_url
        if url.host not in LOCAL_HOSTS and url.scheme != "https":
            raise ValueError("ZITADEL_BASE_URL must use https outside localhost")
        return self

    @model_validator(mode="after")
    def _storage_must_be_durable(self) -> AuthSettings:
        durable = bool(self.database and self.encryption_key)
        half = bool(self.database) ^ bool(self.encryption_key)
        if half:
            raise ValueError(
                "OAuth storage is half-configured: set BOTH DATABASE_URL and "
                "ENCRYPTION_KEY, or neither (with "
                "ALLOW_EPHEMERAL_OAUTH_STORAGE=true for local dev)."
            )
        if durable and self.allow_ephemeral_oauth_storage:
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
