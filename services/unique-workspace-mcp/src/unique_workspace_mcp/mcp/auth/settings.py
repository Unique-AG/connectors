# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

from enum import StrEnum
from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class AuthMode(StrEnum):
    ZITADEL = "zitadel"
    # Only for a server on loopback, which `run_server` keeps a server without auth to.
    NONE = "none"


class AuthSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("MCP_AUTH_")

    mode: AuthMode = AuthMode.ZITADEL


class LocalUserSettings(BaseSettings):
    """Whom a server without sign-in acts for, on a developer's machine only."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("LOCAL_")

    company_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
