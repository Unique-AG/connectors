from typing import Self

from pydantic import BaseModel
from pydantic import Field

from referrals_mcp.contexts.reports.prompt import build_prompt
from referrals_mcp.contexts.reports.settings import ReportSettings
from referrals_mcp.contexts.space_chat import Question
from referrals_mcp.contexts.space_chat import Source
from referrals_mcp.contexts.space_chat import SpaceAnswer
from referrals_mcp.contexts.subjects import Subject


def research_person(settings: ReportSettings, subject: Subject) -> Question:
    """The due-diligence prompt for `subject`, as the report space is asked it. A report is
    free Markdown, so any answer the space settles on is the report.
    """
    return Question(
        space_id=settings.space_id,
        title="Public sources report",
        text=build_prompt(settings.prompt, subject),
        max_run_seconds=settings.max_run_seconds,
    )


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

    @classmethod
    def from_answer(cls, answer: SpaceAnswer) -> Self:
        return cls(text=answer.text, sources=answer.sources)
