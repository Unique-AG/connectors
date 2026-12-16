from typing import Annotated, ClassVar

from mcp_configs import shared_config
from pydantic import AfterValidator
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict

from referrals_mcp.contexts.reports.prompt import check_prompt
from referrals_mcp.contexts.reports.prompt import RESEARCH_PERSON_PROMPT


class ReportSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("REPORTS_")

    # The space (its assistant id) that runs the prompt, with web search turned on.
    space_id: str = Field(min_length=1)
    # The prompt the space runs. Unset, the built-in one; an override tries a change without a
    # release. `check_prompt` says what a template may hold.
    prompt: Annotated[str, AfterValidator(check_prompt)] = RESEARCH_PERSON_PROMPT
    max_run_seconds: float = Field(default=900, gt=0)
