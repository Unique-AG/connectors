from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class PersonSettings(BaseSettings):
    """How the person tools answer, read from PERSON_*."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("PERSON_")

    lookback_years: int = Field(
        default=10,
        ge=1,
        le=100,
        description="A person with no role active within this many years is not shown.",
    )
