from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class SpaceSettings(BaseSettings):
    """How spaces are offered and asked."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("SPACES_")

    # Every tool's description takes room in the model's context, so the rest are only listed.
    max_tools: int = Field(default=40, ge=0, le=200)
    # How long a new space, or one the user lost, can take to show.
    cache_seconds: float = Field(default=60, ge=0, le=3600)
    # Off, the chats a tool opens stay out of the user's chat list in Unique.
    chats_visible: bool = True
    # On, a space acts without asking the user first where it otherwise would.
    auto_approve: bool = False
    poll_seconds: float = Field(default=2, ge=0, le=60)
    # For a client without tasks: how long a call waits before it hands back a chat to check on.
    wait_seconds: float = Field(default=45, ge=0, le=600)
    # For a task: how long one answer may take.
    max_run_seconds: float = Field(default=3600, gt=0, le=86_400)
    max_running_tasks: int = Field(default=50, ge=1)
