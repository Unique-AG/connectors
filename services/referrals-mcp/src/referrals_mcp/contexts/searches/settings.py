from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class WebSearchSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("WEB_SEARCH_")

    # Whether the server offers search_web. Each search is paid for by the Unique deployment.
    enabled: bool = False
    # How many searches one OAuth client runs at once on this server.
    max_running_per_client: int = Field(default=5, ge=1)
