from datetime import date

from pydantic import BaseModel
from pydantic import Field


class EightKItem(BaseModel):
    code: str = Field(description="The 8-K item, e.g. `2.02`.")
    title: str | None = Field(
        description="What the item reports, e.g. `Results of Operations and Financial "
        "Condition`; null for a code today's form does not list, such as the numbered items "
        "8-Ks used before August 2004."
    )


class FilingRef(BaseModel):
    """One filing, with its links on sec.gov."""

    title: str = Field(description="The filer, form and date, e.g. `Apple Inc. 10-K, 2026-11-03`.")
    accession: str = Field(
        description="The filing's accession number, e.g. `0000320193-26-000026`, which "
        "get_filing takes."
    )
    form: str = Field(description="The form, e.g. `10-K`, `10-K/A`, `8-K`, `4`.")
    filed: date = Field(description="When it was filed.")
    period: date | None = Field(
        description="The period it reports on, e.g. the fiscal year's end for a 10-K; null when "
        "the SEC gives none."
    )
    items: list[EightKItem] = Field(description="For an 8-K, the items it reports; else empty.")
    description: str | None = Field(
        description="The SEC's description of its main document, when it gives one."
    )
    url: str = Field(description="The filing's index page on sec.gov, listing every document.")
    document_url: str = Field(description="Its main document on sec.gov.")
