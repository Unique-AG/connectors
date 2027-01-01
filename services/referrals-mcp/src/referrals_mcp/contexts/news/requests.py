from datetime import date
from typing import ClassVar, Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from referrals_mcp.contexts.subjects import person_fields
from referrals_mcp.contexts.subjects import Subject


def news_fields(request: ResearchNews) -> dict[str, str | int]:
    """The request as the skill reads it, optional fields left out."""
    fields: dict[str, str | int] = {"request": request.kind, **person_fields(request.client)}
    if request.since is not None:
        fields["since"] = request.since.isoformat()
    if request.minutes is not None:
        fields["minutes"] = request.minutes
    return fields


class ResearchNews(BaseModel):
    """Find out who is meant, then research what has happened around them lately."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["research_news"] = "research_news"
    client: Subject | str = Field(description="The person by name and place, or an id.")
    since: date | None = None
    minutes: int | None = None
