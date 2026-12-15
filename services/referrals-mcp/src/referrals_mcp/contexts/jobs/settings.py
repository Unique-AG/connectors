from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class JobSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("JOBS_")

    # Jobs kept in memory, running ones included; the README sizes the memory limit for it.
    max_entries: int = Field(default=1000, ge=1)
    # How long one tool call waits for a job before it answers that it is still running. The
    # MCP Hub ends a tool call after 30 seconds.
    wait_seconds: float = Field(default=20, gt=0, le=25)
    # How often a running job asks unique-api whether the space has answered.
    poll_interval_seconds: float = Field(default=2, gt=0)
    # Evicting an unread job younger than this logs a warning: the store is too small.
    unread_warn_seconds: float = Field(default=300, ge=0)
