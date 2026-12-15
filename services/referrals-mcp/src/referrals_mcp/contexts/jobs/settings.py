from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class JobSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("JOBS_")

    # How long one tool call waits for a job before it answers that it is still running. The
    # MCP Hub ends a tool call after 30 seconds.
    wait_seconds: float = Field(default=20, gt=0, le=25)
    # How often a call asks unique-api whether the space has answered.
    poll_interval_seconds: float = Field(default=2, gt=0)
    # Leaves every space chat in Unique instead of deleting it, to read what the space did. The
    # chats name the people researched, so a server only starts with it on loopback.
    keep_chats: bool = False
