from datetime import date

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef


class BeneficialOwner(BaseModel):
    """A holder's latest Schedule 13D or 13G about the company."""

    title: str = Field(
        description="The holder and the filing, e.g. `Example Capital LLC in Example Corp, "
        "SCHEDULE 13G filed 2026-04-29`."
    )
    holder: str = Field(description="The holder's name as filed.")
    holder_cik: int | None = Field(description="The CIK of the account that filed it.")
    form: str = Field(
        description="`SCHEDULE 13D` (may seek to influence the company), `SCHEDULE 13G` "
        "(passive), an amendment such as `SCHEDULE 13G/A`, or `SC 13D`/`SC 13G` before "
        "2024-12-18."
    )
    filed: date = Field(description="When it was filed.")
    event_date: date | None = Field(
        description="The date the stake is reported as of; null for a free-text filing."
    )
    percent_of_class: float | None = Field(
        description="The percent of the class held, e.g. `7.48`; null for a free-text filing."
    )
    shares: int | float | None = Field(description="The shares held; null for a free-text filing.")
    security: str | None = Field(description="The class held, e.g. `Common Stock`.")
    structured: bool = Field(
        description="True when read from the SEC's structured format; false for a free-text "
        "filing before 2024-12-18, whose stake get_filing reads."
    )
    accession: str = Field(description="The filing's accession number.")
    url: str = Field(description="The filing on sec.gov.")


class GetBeneficialOwnersResult(BaseModel):
    company: CompanyRef = Field(description="The company whose stock is held.")
    holders: list[BeneficialOwner] = Field(
        description="Each holder's latest filing, largest stake first; free-text filings last, "
        "newest first."
    )
    filings_read: int = Field(description="How many Schedule 13D and 13G filings were read.")
    reason: str | None = Field(
        description="`no_matching_filings` when no Schedule 13D or 13G about the company was "
        "filed in the dates asked; otherwise null."
    )
    notes: list[str] = Field(description="How to read the result.")
