import re
from typing import ClassVar, Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import ValidationError

from referrals_mcp.contexts.networks import answer_json
from referrals_mcp.contexts.networks import Candidate
from referrals_mcp.contexts.networks import read_answer
from referrals_mcp.contexts.news.requests import ResearchNews
from referrals_mcp.contexts.space_chat import SpaceAnswerError

# Unique numbers each link of an answer with such a mark, for its own chat.
_LINK_MARK = re.compile(r"<sup>\d+</sup>")


def read_news(request: ResearchNews, text: str) -> NewsResult:
    """The space's answer `text` to `request`, which `follow_up` has accepted. The news come in
    the skill's `news-answer` shape. An answer that ends before them, as when the name fits
    several people, comes in the `network-answer` shape every request shares.
    """
    news = _news(text)
    if news is None:
        return _without_news(text)
    asked_for = request.client if isinstance(request.client, str) else None
    # A candidate `nc-…` who became a client has a `cw-…` id too, and either may name them.
    if (
        asked_for is not None
        and asked_for[:3] == news.person.id[:3]
        and asked_for != news.person.id
    ):
        raise SpaceAnswerError("answer about another person")
    return NewsResult(
        status="done",
        narrative=_LINK_MARK.sub("", news.narrative),
        candidates=[],
        person=news.person,
        since=news.since,
        generated_at=news.generated_at,
    )


def _news(text: str) -> _SpaceNewsAnswer | None:
    block = answer_json(text)
    assert block is not None, "follow_up accepts only an answer with a readable block"
    try:
        return _SpaceNewsAnswer.model_validate_json(block)
    except ValidationError:
        return None


def _without_news(text: str) -> NewsResult:
    block = read_answer(text)
    assert block is not None, "follow_up accepts only an answer with a readable block"
    if block.status == "failed":
        # Its reason is the space's own text, which may quote its instructions or its files.
        raise SpaceAnswerError("failed in the space")
    if block.status not in ("needs_choice", "not_found"):
        raise SpaceAnswerError("answered without the skill")
    return NewsResult(
        status=block.status,
        narrative="",
        candidates=block.candidates,
        person=None,
        since="",
        generated_at="",
    )


class NewsPerson(BaseModel):
    """The person the news are about."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore", frozen=True)

    id: str = Field(
        min_length=1,
        description="Their id, to name them by in a later request of any research tool: `nc-…` "
        "or `cw-…`.",
    )
    name: str = Field(description="Their full name.")
    headline: str = Field(default="", description="Role and organisation, one line.")
    location: str = Field(default="", description="Where they are based.")


class _SpaceNewsAnswer(BaseModel):
    """The JSON a finished request for news ends with."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore", frozen=True)

    answer_schema: Literal["news-answer"] = Field(alias="schema")
    status: Literal["done"]
    person: NewsPerson
    since: str
    generated_at: str
    narrative: str = Field(min_length=1)


class NewsResult(BaseModel):
    """What the news research answered."""

    status: Literal["needs_choice", "not_found", "done"] = Field(
        description="`needs_choice`: the name fits several people, see candidates. `not_found`: "
        "nobody fits. `done`: the research finished, also when it found nothing new."
    )
    narrative: str = Field(
        description="With `done`: the news for a reader, in Markdown. First what stands out and "
        "what may come next, then each finding with its day and links to its pages, and last "
        "what could not be found."
    )
    candidates: list[Candidate] = Field(description="With `needs_choice`: who the name could mean.")
    person: NewsPerson | None = Field(description="With `done`: the person the news are about.")
    since: str = Field(
        description="With `done`: the first day that counted as news, YYYY-MM-DD; else empty."
    )
    generated_at: str = Field(description="With `done`: when it was written, ISO 8601; else empty.")
