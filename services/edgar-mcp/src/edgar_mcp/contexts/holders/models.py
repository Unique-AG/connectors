from datetime import date
from typing import Literal

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef

type StakeBasis = Literal["one_person", "same_for_all", "filing_total", "largest_person"]


class ReportingPerson(BaseModel):
    """One of the persons that file a Schedule 13D or 13G jointly."""

    name: str = Field(description="The person's name as filed.")
    cik: int | None = Field(
        description="The person's CIK; a Schedule 13D gives it, a 13G does not."
    )
    shares: int | float | None = Field(description="The shares this person reports.")
    percent_of_class: float | None = Field(
        description="The percent of the class this person reports."
    )


class BeneficialOwner(BaseModel):
    """A holder's latest Schedule 13D or 13G about the company."""

    title: str = Field(
        description="The holder and the filing, e.g. `Example Capital LLC in Example Corp, "
        "SCHEDULE 13G filed 2026-04-29`, with the class when the holder is listed for several."
    )
    holder: str = Field(
        description="The holder's name as filed; for a joint filing, its person with the "
        "largest stake."
    )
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
    stake_basis: StakeBasis | None = Field(
        description="Where `percent_of_class` and `shares` come from: `one_person` filed; "
        "`same_for_all` the joint filers report one position, its amounts readable; "
        "`filing_total` the joint filers differ or give no amounts, and this is the filing's own "
        "total; `largest_person` they differ, the filing "
        "states no total as a number, and this is the largest person's, so the group may hold "
        "more. Null for a free-text filing."
    )
    reporting_persons: list[ReportingPerson] = Field(
        description="Each person of a joint filing with its own amount; empty when one person "
        "files or the filing is free text."
    )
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
        description="Each holder's latest filing per class of stock, largest stake first; "
        "free-text filings last, newest first."
    )
    filings_read: int = Field(description="How many Schedule 13D and 13G filings were read.")
    reason: str | None = Field(
        description="`no_matching_filings` when no filing read is about the company's stock; "
        "otherwise null."
    )
    notes: list[str] = Field(description="How to read the result.")
