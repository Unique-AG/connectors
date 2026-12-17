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
    # Leaves every space chat in Unique, listed in the run user's chats, instead of deleting it,
    # to read what the space did. The chats name the people researched, so a server only starts
    # with it on loopback.
    keep_chats: bool = False
    # How many jobs may run at once. A job holds its place until this server sees it end, when a
    # call polls it, or its space's NETWORK_MAX_RUN_SECONDS has passed, since the space runs on
    # whether or not anyone polls it.
    max_running: int = Field(default=20, ge=1)
    # How many chats one sign-in may open per hour: its researches, and the jobs get_job makes
    # again once their chat is gone. Polling a running job, with get_job or the progress view, is
    # not counted, so a run of hours is followed to its end.
    starts_per_hour: int = Field(default=30, ge=1)
