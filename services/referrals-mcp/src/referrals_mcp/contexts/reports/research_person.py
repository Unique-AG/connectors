from pydantic import BaseModel
from pydantic import Field

from referrals_mcp.contexts.reports.prompt import build_prompt
from referrals_mcp.contexts.reports.settings import ReportSettings
from referrals_mcp.contexts.space_chat import ask_space
from referrals_mcp.contexts.space_chat import Source
from referrals_mcp.contexts.subjects import Subject
from referrals_mcp.upstream import Upstream

# The chat is visible to the run user until it is deleted, so its title never names the subject.
_CHAT_TITLE = "Public sources report"


async def research_person(
    *,
    upstream: Upstream,
    settings: ReportSettings,
    subject: Subject,
    poll_interval_seconds: float,
    job_id: str,
) -> Report:
    """Runs the due-diligence prompt for `subject` in the report space and returns its report."""
    answer = await ask_space(
        upstream=upstream,
        space_id=settings.space_id,
        title=_CHAT_TITLE,
        text=build_prompt(settings.prompt, subject),
        follow_up=_take_any,
        follow_ups=0,
        poll_interval_seconds=poll_interval_seconds,
        max_run_seconds=settings.max_run_seconds,
        job_id=job_id,
    )
    return Report(text=answer.text, sources=answer.sources)


def _take_any(_text: str) -> None:
    """A report is free Markdown, so any answer the space settles on is taken."""


class Report(BaseModel):
    """What the space answered."""

    text: str = Field(
        description="The report in Markdown, with its own source annex and search query log."
    )
    sources: list[Source] = Field(
        description=(
            "The sources the space cited with a link, by number. A source without a link, such "
            "as an uploaded file, is left out, so numbers may be missing."
        )
    )
