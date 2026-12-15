from typing import Annotated, ClassVar

from mcp_configs import shared_config
from pydantic import AfterValidator
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict

from referrals_mcp.contexts.networks.requests import check_network_prompt
from referrals_mcp.contexts.networks.requests import NETWORK_PROMPT


class NetworkSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("NETWORK_")

    # The space (its assistant id) with the network research skill and web search.
    space_id: str = Field(min_length=1)
    # What the space is sent, with the request's JSON object in place of `{request}`. Unset, the
    # built-in one; an override tries a change without a release.
    prompt: Annotated[str, AfterValidator(check_network_prompt)] = NETWORK_PROMPT
    # A request may ask for up to 180 minutes of research; finding the person and drawing the
    # result come on top.
    max_run_seconds: float = Field(default=14400, gt=0)
