from datetime import date
from datetime import datetime

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef


class InsiderTransaction(BaseModel):
    """One transaction an insider reported, with the filing that reported it."""

    title: str = Field(
        description="Who reported it and on which form, e.g. `Jane Doe, Form 4 filed 2026-09-09`."
    )
    insider: str = Field(
        description="The reporting owner's name as filed, e.g. `Doe Jane`; several are joined "
        "with `and` for a joint filing."
    )
    insider_cik: int = Field(description="The reporting owner's CIK.")
    relationship: str = Field(
        description="Their relationship to the company, e.g. `Director, CEO, 10% owner`."
    )
    form: str = Field(description="`3`, `4` or `5`, or an amendment such as `4/A`.")
    filed: date = Field(description="When the form was filed.")
    transaction_date: date | None = Field(description="When the transaction took place.")
    code: str = Field(
        description="The form's transaction code: `S` sale, `P` purchase, `A` grant, `M` exercise, "
        "`F` shares withheld to pay an exercise price or tax, `G` gift."
    )
    code_meaning: str = Field(
        description="What the code means, e.g. `Open-market or private sale`."
    )
    security: str = Field(description="The security, e.g. `Common Stock` or `Stock Option`.")
    derivative: bool = Field(
        description="True for an option, a restricted stock unit or another derivative; its "
        "price is that of the derivative, not of the stock."
    )
    shares: float | None = Field(description="How many shares or units.")
    price: float | None = Field(description="The price per share or unit, as reported.")
    acquired: bool | None = Field(
        description="True when acquired, false when disposed of; null when the form gives neither."
    )
    owned_after: float | None = Field(
        description="What the insider held of this security after the transaction."
    )
    direct: bool | None = Field(
        description="True when held directly, false when indirectly, such as through a trust."
    )
    accession: str = Field(description="The filing's accession number.")
    url: str = Field(description="The form on sec.gov, as the SEC renders it.")


class GetInsiderTransactionsResult(BaseModel):
    company: CompanyRef = Field(description="The company whose stock was traded.")
    transactions: list[InsiderTransaction] = Field(
        description="The transactions in the filings read, newest filing first."
    )
    filings_read: int = Field(description="How many Form 3, 4 and 5 filings this call read.")
    filings_matching: int = Field(
        description="How many Form 3, 4 and 5 filings in the dates asked the SEC's filing list "
        "holds; a lower bound when notes say older pages of it were not read."
    )
    next_cursor: str | None = Field(
        description="Set when older matching filings exist: pass it as `cursor` to read them."
    )
    reason: str | None = Field(
        description="`no_matching_filings` when the company has no Form 3, 4 or 5 in the dates "
        "asked; otherwise null."
    )
    as_of: datetime = Field(
        description="When the filing list was fetched from the SEC; it is reused for 30 minutes."
    )
    notes: list[str] = Field(description="How to read the result.")
