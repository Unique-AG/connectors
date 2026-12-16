from datetime import date
import re
from typing import ClassVar, Literal
import unicodedata

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from swiss_registry_mcp.upstream import NoticeLanguage

UID_DIGITS = 9
Change = Literal["entered", "left"]
NoticeSource = Literal["live", "archive"]

PERSON_SOURCE = (
    "Source: SHAB, Swiss Official Gazette of Commerce: amtsblattportal.ch from September 2018 "
    "and the shab.ch archive from 2002 to August 2018, with company data from Zefix. Not "
    "official publications; the signed publication and the certified register extract are "
    "binding."
)


class PersonEntry(BaseModel):
    """One person line of one notice: who entered or left the register, and in which role."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    last_name: str
    first_name: str
    origin: str | None = Field(description="The place of origin without its von/de/da.")
    residence: str | None = Field(description="Null for the old name of a renamed person.")
    role: str = Field(description="The role as the notice words it. Empty when it names none.")
    on_board: bool = Field(description="Whether the role sits on the board of directors.")
    change: Change
    name_split_uncertain: bool = Field(
        default=False,
        description="True when the line has no comma and more than two words, so the split "
        "between last_name and first_name is a guess.",
    )


_RENAMED = re.compile(r"\((?:neu|nouveau|nuovo)\)")


class LiveCompany(BaseModel):
    """A company read from the structured part of a live notice."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    source: Literal["live"] = "live"
    uid: str = Field(description="Nine digits, without separators.")
    name: str

    @property
    def id(self) -> str:
        return self.uid


class ArchiveCompany(BaseModel):
    """An archive notice's company. An archive notice has no structured data, but its closing
    line pairs its own archive id with the company's UID or CH-ID.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    source: Literal["archive"] = "archive"
    register_id: str = Field(description="The UID (nine digits) or the CH-ID (eleven digits).")
    title: str = Field(description="The archive's title: the company's name and seat then.")

    @property
    def id(self) -> str:
        return self.register_id

    @property
    def name(self) -> str:
        """The name in the title `Name, Seat`, which after a move or rename reads
        `Old, Seat, (neu) New, Seat`, or with `(nouveau)` or `(nuovo)`.
        """
        latest = _RENAMED.split(self.title)[-1]
        return latest.rpartition(",")[0].strip() or self.title


class PersonEvent(BaseModel):
    """A person entry placed in the notice that published it."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    entry: PersonEntry
    published: date
    notice_id: str
    language: NoticeLanguage | None = Field(description="Null for an archive notice.")
    company: LiveCompany | ArchiveCompany = Field(discriminator="source")
    renamed_to: PersonEntry | None = Field(
        default=None, description="For the exit a rename gives the old name, the new name's entry."
    )

    @property
    def source(self) -> NoticeSource:
        return self.company.source

    @property
    def company_name(self) -> str:
        return self.company.name

    @property
    def company_id(self) -> str:
        """The UID, or for an archive notice older than the UID, the CH-ID."""
        return self.company.id


def plain(text: str) -> str:
    return " ".join(text.casefold().split())


def fold(text: str) -> str:
    """`plain` without diacritics, to compare places: Zurich is Zürich."""
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", plain(text))
        if not unicodedata.combining(char)
    )


def company_folds(events: list[PersonEvent]) -> dict[str, str]:
    """Each CH-ID mapped to the one UID whose notices carry the same plain company name."""
    # ponytail: matched by name, so a company renamed between its CH-ID and UID notices stays two.
    uids: dict[str, set[str]] = {}
    for event in events:
        if len(event.company_id) == UID_DIGITS:
            uids.setdefault(plain(event.company_name), set()).add(event.company_id)
    named: dict[str, set[str]] = {}
    for event in events:
        if len(event.company_id) != UID_DIGITS:
            named.setdefault(event.company_id, set()).update(
                uids.get(plain(event.company_name), ())
            )
    return {chid: next(iter(found)) for chid, found in named.items() if len(found) == 1}
