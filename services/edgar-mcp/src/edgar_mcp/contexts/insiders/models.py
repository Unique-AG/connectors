from datetime import date
from datetime import datetime

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef


class Insider(BaseModel):
    """A reporting owner of a Form 3, 4 or 5."""

    cik: int = Field(description="Their CIK.")
    name: str | None = Field(description="Their name as filed, e.g. `Doe Jane`.")
    relationship: str | None = Field(
        description="Their relationship to the company, e.g. `Director, CEO, 10% owner`; null "
        "when the form ticks none."
    )


class InsiderTransaction(BaseModel):
    """One transaction an insider reported, with the filing that reported it."""

    title: str = Field(
        description="Who, what and when, unique in the result, e.g. `Doe Jane: S 400 sh on "
        "2026-11-21, Form 4 filed 2026-11-25`."
    )
    accession: str = Field(description="The filing's accession number, as in `filings`.")
    form: str = Field(description="`3`, `4` or `5`, or an amendment such as `4/A`.")
    filed: date = Field(description="When the form was filed.")
    amends_filed: date | None = Field(
        description="On an amendment: the filing date of the same insiders' form it amends."
    )
    transaction_date: date | None = Field(description="When the transaction took place.")
    code: str | None = Field(
        description="The form's transaction code: `S` sale, `P` purchase, `A` grant, `M` exercise, "
        "`F` shares withheld to pay an exercise price or tax, `G` gift."
    )
    code_meaning: str | None = Field(
        description="What the code means, e.g. `Open-market or private sale`."
    )
    security: str = Field(description="The security, e.g. `Common Stock` or `Stock Option`.")
    derivative: bool = Field(
        description="True for an option, a restricted stock unit or another derivative; its "
        "price is that of the derivative, not of the stock."
    )
    shares: float | None = Field(description="How many shares or units.")
    price: float | None = Field(description="The price per share or unit, as reported.")
    exercise_price: float | None = Field(
        description="For a derivative, its exercise or conversion price."
    )
    underlying_shares: float | None = Field(
        description="For a derivative, how many shares of the underlying security it covers."
    )
    acquired: bool | None = Field(
        description="True when acquired, false when disposed of; null when the form gives neither."
    )
    owned_after: float | None = Field(
        description="What the insiders held of this security after the transaction, in this "
        "line only (direct, or this one indirect holding): not their total."
    )
    direct: bool | None = Field(
        description="True when held directly, false when indirectly, such as through a trust."
    )
    ownership_nature: str | None = Field(
        description="For an indirect holding, how it is held, e.g. `By Trust`."
    )
    footnotes: list[str] = Field(
        description="Ids of the footnotes on this row, e.g. `F1`; their texts are in the "
        "filing's `footnotes`."
    )
    url: str = Field(description="The form on sec.gov, as the SEC renders it.")


class InsiderFiling(BaseModel):
    """A Form 3, 4 or 5 whose transactions are in the result."""

    title: str = Field(
        description="Who filed it and when, e.g. `Doe Jane, Form 4 filed 2026-11-25`."
    )
    accession: str = Field(description="The filing's accession number.")
    form: str = Field(description="`3`, `4` or `5`, or an amendment such as `4/A`.")
    filed: date = Field(description="When the form was filed.")
    amends_filed: date | None = Field(
        description="On an amendment: the filing date of the same insiders' form it amends."
    )
    insiders: list[Insider] = Field(description="Its reporting owners; several for a joint filing.")
    under_10b5_1_plan: bool | None = Field(
        description="The form's box for trades under a Rule 10b5-1 plan, which footnotes tie to "
        "rows; null on forms from before April 2023, which had no box."
    )
    footnotes: dict[str, str] = Field(
        description="The texts of the footnotes its rows point to, by id."
    )
    remarks: str | None = Field(description="The filer's remarks, e.g. what an amendment corrects.")
    url: str = Field(description="The form on sec.gov, as the SEC renders it.")


class GetInsiderTransactionsResult(BaseModel):
    company: CompanyRef = Field(description="The company whose stock was traded.")
    transactions: list[InsiderTransaction] = Field(
        description="The transactions in the filings read, newest filing first."
    )
    filings: list[InsiderFiling] = Field(
        description="The forms the transactions come from, with their insiders and footnotes."
    )
    filings_read: int = Field(
        description="How many Form 3, 4 and 5 filings this answer covers, including those left out."
    )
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
