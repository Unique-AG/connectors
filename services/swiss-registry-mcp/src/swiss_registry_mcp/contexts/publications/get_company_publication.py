from datetime import date
from uuid import UUID

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.sources import PdfUrl
from swiss_registry_mcp.contexts.sources import shab_pdf_url
from swiss_registry_mcp.contexts.sources import SHAB_SOURCE
from swiss_registry_mcp.contexts.sources import Source
from swiss_registry_mcp.upstream import Upstream


class PublicationNotFoundError(Exception):
    """SHAB has no notice with the requested publication id."""


async def get_company_publication(
    *, upstream: Upstream, publication_id: UUID, offset: int, max_chars: int
) -> PublicationText:
    notice = await upstream.shab.get_notice(publication_id)
    if notice is None:
        raise PublicationNotFoundError(
            f"No SHAB notice has the publication id {publication_id}. "
            "Take publication_id values from list_company_publications."
        )
    # Only commercial register notices have a ready text. Others list their values instead.
    text = notice.publication_text or "\n".join(f"{path}: {value}" for path, value in notice.fields)
    end = min(offset + max_chars, len(text))
    return PublicationText(
        text=text[offset:end],
        offset=offset,
        total_chars=len(text),
        next_offset=end if end < len(text) else None,
        journal_number=notice.journal_number,
        journal_date=notice.journal_date,
        capital_nominal=notice.capital_nominal,
        capital_paid=notice.capital_paid,
        pdf_url=shab_pdf_url(publication_id),
        source=SHAB_SOURCE,
    )


class PublicationText(BaseModel):
    text: str = Field(
        description="The notice's text from `offset`, at most `max_chars` characters. A notice "
        "outside the commercial register has no prose text and lists its values as `path: value`."
    )
    offset: int = Field(description="Where `text` starts in the whole text, in characters.")
    total_chars: int = Field(description="The length of the whole text, in characters.")
    next_offset: int | None = Field(
        description="Pass it as `offset` to read on. Null once `text` reaches the end."
    )
    journal_number: str | None = Field(description="The register office's journal number.")
    journal_date: date | None = Field(description="The day of the register office's journal entry.")
    capital_nominal: str | None = Field(
        description="The nominal capital as the notice states it, when it records one."
    )
    capital_paid: str | None = Field(
        description="The paid-in capital as the notice states it, when it records one."
    )
    pdf_url: PdfUrl
    source: Source
