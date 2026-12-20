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
    # Keeps every space chat in Unique, to read what the space did. The chats name the people
    # researched, so a server only starts with it on loopback.
    keep_chats: bool = False
    # How many jobs one pool user runs at once. Unique runs all of a user's chats in one sandbox
    # pod, so the server runs at most this many times the pool's users.
    max_jobs_per_user: int = Field(default=2, ge=1)
    # How often the leases older than NETWORK_MAX_RUN_SECONDS are swept: their chats deleted
    # and their places freed.
    sweep_interval_seconds: float = Field(default=300, gt=0)

    def max_running_jobs(self, users: int) -> int:
        """The server's cap on running jobs, over a pool of `users`."""
        return users * self.max_jobs_per_user
