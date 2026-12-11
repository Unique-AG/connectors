from datetime import date
from datetime import datetime
from typing import ClassVar
from uuid import UUID

from pydantic import AliasGenerator
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic.alias_generators import to_camel

from swiss_registry_mcp.upstream.zefix_models import Localized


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


class Notice(BaseModel):
    """What a notice's XML body holds. Only commercial register notices carry `publication_text`;
    `fields` lists every other value of its content as `path/to/element` and text.
    """

    publication_text: str | None
    journal_number: str | None
    journal_date: date | None
    capital_nominal: str | None
    capital_paid: str | None
    fields: list[tuple[str, str]]
