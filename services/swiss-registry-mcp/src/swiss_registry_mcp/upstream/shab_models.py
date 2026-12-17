from datetime import date
from datetime import datetime
from typing import Annotated, ClassVar, Literal
from uuid import UUID

from pydantic import AliasGenerator
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic.alias_generators import to_camel

from swiss_registry_mcp.upstream.zefix_models import Localized

NoticeLanguage = Literal["de", "fr", "it"]


class PublicationMeta(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(
        alias_generator=AliasGenerator(validation_alias=to_camel)
    )

    id: UUID
    publication_number: str
    publication_date: datetime
    sub_rubric: str
    title: Localized


class PublicationItem(BaseModel):
    meta: PublicationMeta


class PublicationPage(BaseModel):
    content: list[PublicationItem]
    total: int


class ArchiveRow(BaseModel):
    """A notice as the archive lists it. `heading` is `hr` for the commercial register."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        alias_generator=AliasGenerator(validation_alias=to_camel)
    )

    id: Annotated[str, Field(description="Digits, at times with a suffix", pattern=r"^\w{1,40}$")]
    heading: str
    title: str
    publication_time: datetime


class ArchivePage(BaseModel):
    content: list[ArchiveRow]
    total: int


class ArchiveNotice(BaseModel):
    """One archive notice's text. `register_id` is the UID (nine digits) or CH-ID (eleven) its
    closing line pairs with its archive id, the company the notice is about. None without one.
    """

    text: str
    register_id: str | None


class Notice(BaseModel):
    """What a notice's XML body holds, `fields` being every other value as `path/to/element`."""

    publication_text: str | None
    journal_number: str | None
    journal_date: date | None
    capital_nominal: str | None
    capital_paid: str | None
    company_uid: str | None = Field(
        description="The structured company's UID (nine digits), never the first UID in the "
        "text, which is often the auditor's."
    )
    company_name: str | None
    language: NoticeLanguage | None
    fields: list[tuple[str, str]]
