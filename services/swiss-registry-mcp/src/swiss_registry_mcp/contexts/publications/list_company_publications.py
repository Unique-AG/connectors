from datetime import date
from uuid import UUID

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.sources import PdfUrl
from swiss_registry_mcp.contexts.sources import shab_pdf_url
from swiss_registry_mcp.contexts.sources import SHAB_SOURCE
from swiss_registry_mcp.contexts.sources import Source
from swiss_registry_mcp.upstream import Language
from swiss_registry_mcp.upstream import SHAB_MAX_ROWS
from swiss_registry_mcp.upstream import Upstream


async def list_company_publications(
    *,
    upstream: Upstream,
    uid: str,
    date_from: date | None,
    date_to: date | None,
    sub_rubric: str | None,
    page: int,
    page_size: int,
    language: Language,
) -> PublicationList:
    found = await upstream.shab.list_publications(
        uid=uid,
        page=page,
        size=page_size,
        date_from=date_from,
        date_to=date_to,
        sub_rubric=sub_rubric,
    )
    rows = [
        PublicationRow(
            publication_date=item.meta.publication_date.date(),
            publication_number=item.meta.publication_number,
            publication_id=item.meta.id,
            sub_rubric=item.meta.sub_rubric,
            title=item.meta.title.pick(language),
            pdf_url=shab_pdf_url(item.meta.id),
        )
        for item in found.content
    ]
    return PublicationList(
        publications=rows,
        total=found.total,
        has_more=(page + 1) * page_size < min(found.total, _reachable_rows(page_size)),
        source=SHAB_SOURCE,
    )


def _reachable_rows(page_size: int) -> int:
    """The rows on the pages of `page_size` that end within SHAB's first 10,000."""
    return SHAB_MAX_ROWS // page_size * page_size


class PublicationRow(BaseModel):
    publication_date: date = Field(description="The day SHAB published the notice.")
    publication_number: str = Field(description="SHAB's number for it, such as HR02-1000000000.")
    publication_id: UUID = Field(description="Pass it to `get_company_publication` for the text.")
    sub_rubric: str = Field(
        description="SHAB's kind of notice, such as HR01 (new entry), HR02 (change) or HR03 "
        "(deletion) in the commercial register."
    )
    title: str | None = Field(
        description="The title in the requested language, else in German, then any available "
        "language. Null if it has none."
    )
    pdf_url: PdfUrl


class PublicationList(BaseModel):
    publications: list[PublicationRow] = Field(description="One page, newest first.")
    total: int = Field(description="How many notices match, over every page.")
    has_more: bool = Field(
        description="True when older notices follow on `page + 1`; the last row is not the oldest."
    )
    source: Source
