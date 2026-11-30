# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

from typing import ClassVar

from mcp_configs import RetrySettings
from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class SecRetrySettings(RetrySettings):
    """Retries the SEC's server errors only. A 403 or 429 means the SEC throttled us, and a
    retry would only prolong it.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("SEC_RETRY_")

    max_attempts: int = Field(default=3, ge=1)
    max_wait_seconds: float = Field(default=10, ge=0)
    statuses: frozenset[int] = frozenset({500, 502, 503, 504})


class UpstreamSettings(BaseSettings):
    """How the server calls the SEC."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("SEC_")

    # The SEC refuses requests without a User-Agent naming the company and an admin contact:
    # "Company Name admin@company.com".
    user_agent: str = Field(min_length=1, pattern=r"^\S.*\s\S+@\S+\.\S+$")
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    retry: SecRetrySettings = Field(default_factory=SecRetrySettings)
