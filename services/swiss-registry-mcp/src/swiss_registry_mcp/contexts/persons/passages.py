from datetime import date
import re

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.persons.identity import same_name
from swiss_registry_mcp.contexts.persons.models import NoticeSource
from swiss_registry_mcp.contexts.persons.notices import ReadNotice

MAX_PASSAGES = 10
_BEFORE = 150
_AFTER = 350
UNPARSED_DESCRIPTION = (
    f"Not parsed: at most {MAX_PASSAGES} passages, newest first, of notices that name this name "
    "but that the tools could not read for it, such as French prose. Read them yourself; they "
    "may be about another person of the same name."
)


class UnparsedPassage(BaseModel):
    """Notice text that names the person, quoted as is and not parsed."""

    notice_id: str = Field(description="The notice's id in its source.")
    source: NoticeSource = Field(
        description="live: amtsblattportal.ch, from September 2018. archive: shab.ch, earlier."
    )
    published: date = Field(description="The day the notice was published.")
    company: str = Field(description="The company the notice is about.")
    text: str = Field(
        description=f"The notice text around the name, at most {_BEFORE + _AFTER} characters "
        "besides the name."
    )


def unparsed_passages(
    notices: list[ReadNotice], last_name: str, first_name: str
) -> list[UnparsedPassage]:
    """The passages that name `last_name` and the first of `first_name`, as the search does, in
    the notices with no entry for that name whose split the parser is sure of, newest first.
    """
    first_name = first_name.split(maxsplit=1)[0]
    pattern = _name(last_name, first_name)
    return [
        UnparsedPassage(
            notice_id=notice.id,
            source=notice.company.source,
            published=notice.published,
            company=notice.company.name,
            text=notice.text[start:end].strip(),
        )
        for notice in sorted(notices, key=lambda notice: notice.published, reverse=True)
        if not any(
            same_name(event.entry, last_name, first_name) and not event.entry.name_split_uncertain
            for event in notice.events
        )
        for start, end in _windows(notice.text, pattern)
    ]


def cut_notes(passages: list[UnparsedPassage]) -> list[str]:
    cut = len(passages) - MAX_PASSAGES
    return [f"Passages cut from `unparsed`: {cut}."] if cut > 0 else []


def _name(last_name: str, first_name: str) -> re.Pattern[str]:
    """The name as `Last, First`, with titles such as Dr. between, or as `First Last`."""
    last, first = (r"\s+".join(map(re.escape, name.split())) for name in (last_name, first_name))
    return re.compile(rf"\b{last},?\s+(?:\S+\.\s+)*{first}\b|\b{first}\s+{last}\b", re.IGNORECASE)


def _windows(text: str, pattern: re.Pattern[str]) -> list[tuple[int, int]]:
    """The span around each mention, skipping one the span before already holds."""
    spans: list[tuple[int, int]] = []
    for match in pattern.finditer(text):
        if not spans or match.start() >= spans[-1][1]:
            spans.append((max(0, match.start() - _BEFORE), match.end() + _AFTER))
    return spans
