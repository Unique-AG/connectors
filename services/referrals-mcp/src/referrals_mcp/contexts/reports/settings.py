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
    # Reports kept in memory, running ones included; the README sizes the memory limit for it.
    max_entries: int = Field(default=1000, ge=1)
    # How long one tool call waits for a report before it answers that it is still running. The
    # MCP Hub ends a tool call after 30 seconds.
    wait_seconds: float = Field(default=20, gt=0, le=25)
    poll_interval_seconds: float = Field(default=2, gt=0)
    max_run_seconds: float = Field(default=900, gt=0)
    # Evicting an unread report younger than this logs a warning: the store is too small.
    unread_warn_seconds: float = Field(default=300, ge=0)
