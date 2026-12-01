from datetime import date
from datetime import datetime

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef


class FinancialValue(BaseModel):
    """One figure a company reported, with the filing that reported it."""

    title: str = Field(
        description="What the figure is, e.g. `Apple Inc. revenue, 2025-09-28 to 2026-09-26`."
    )
    cik: int = Field(description="The company's CIK; `companies` has its name and ticker.")
    metric: str = Field(description="The metric as asked for, e.g. `revenue`.")
    concept: str = Field(
        description="The XBRL concept that answered it, e.g. "
        "`us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax`."
    )
    label: str = Field(description="The SEC's label for that concept.")
    unit: str = Field(description="The unit, e.g. `USD`, `USD/shares`, `shares`, `EUR`.")
    period_start: date | None = Field(
        description="The period's first day; null for a figure at one date, such as a "
        "balance-sheet figure."
    )
    period_end: date = Field(description="The period's last day, or the figure's date.")
    value: float = Field(description="The figure, in `unit`, unscaled: 478834000000 is $478.8B.")
    form: str = Field(description="The form of the filing that reported it, e.g. `10-K`.")
    filed: date = Field(description="When that filing was filed.")
    accession: str = Field(description="That filing's accession number.")
    url: str = Field(description="That filing's index page on sec.gov.")
    derived: bool = Field(
        description="Computed here from reported figures, as `derivation` says: no filing "
        "reports it as such."
    )
    derivation: str | None = Field(
        description="How a derived figure was computed, e.g. `fiscal year to 2026-09-26 − 9 "
        "months to 2026-06-27 from 0000320193-26-000020`, the subtracted figure's filing; null "
        "for a reported one."
    )


class Missing(BaseModel):
    cik: int = Field(description="The company's CIK.")
    metric: str | None = Field(description="The metric; null when the whole company is missing.")
    reason: str = Field(
        description="`not_loaded`: the nightly company facts are not loaded yet; "
        "`no_financial_data`: the company files no XBRL financials; "
        "`metric_not_reported`: it reports none of the metric's concepts; "
        "`no_data_for_periods`: it reports the metric, but not for these periods; "
        "`not_derived`: no filing reports it for these periods, and it is not computed from "
        "those that do, as the message says; "
        "`not_in_company_facts`: it filed financial statements lately, and the SEC's company "
        "facts hold none of its figures, or the nightly file holds none and the live ones "
        "couldn't be read, so try again shortly."
    )
    message: str = Field(description="One sentence for the reader.")

    @classmethod
    def not_loaded(cls, *, cik: int) -> Missing:
        return cls(
            cik=cik,
            metric=None,
            reason="not_loaded",
            message="The SEC's company facts are not loaded yet; try again later.",
        )

    @classmethod
    def no_financial_data(cls, *, cik: int, name: str) -> Missing:
        """For a company the loaded file lacks, which has every company that files XBRL data."""
        return cls(
            cik=cik,
            metric=None,
            reason="no_financial_data",
            message=f"{name} files no XBRL financial data with the SEC, as many funds, shells "
            "and foreign issuers do, or no filer has this CIK. list_filings shows what it files.",
        )


class FinancialsCompany(CompanyRef):
    """A company found, and when its figures were read."""

    as_of: datetime | None = Field(
        description="When its figures were read from the SEC: the nightly file's time or, for a "
        "company that filed a 10-K, 10-Q, 20-F or 40-F the nightly file lacks, the time its "
        "facts were read live. Null before the first load."
    )


class NotFound(BaseModel):
    company: str = Field(description="The company as asked for.")
    reason: str = Field(description="`company_not_found`: no such ticker or CIK in EDGAR.")


class GetFinancialsResult(BaseModel):
    values: list[FinancialValue] = Field(
        description="The figures: per company and metric, the most recent period first."
    )
    companies: list[FinancialsCompany] = Field(description="The companies found, as asked.")
    missing: list[Missing] = Field(description="What could not be answered, and why.")
    not_found: list[NotFound] = Field(description="The companies not found.")
    as_of: date | None = Field(
        description="The date of the SEC's companyfacts file the last completed load read; null "
        "before the first. A load in progress may already have newer figures for some companies, "
        "or read live, as each company's `as_of` in `companies` says."
    )
    notes: list[str] = Field(description="How to read the figures.")


class TooManyValuesError(Exception):
    def __init__(self, asked: int, most: int) -> None:
        super().__init__(
            f"That asks for up to {asked} figures (companies × metrics × periods, a statement "
            f"counting as its metrics); one call gives at most {most}. Ask for fewer, or split "
            "the question into several calls."
        )


class UnknownMetricError(Exception):
    def __init__(self, metric: str) -> None:
        super().__init__(
            f"'{metric}' is neither a metric alias nor an XBRL concept such as "
            "`us-gaap:ResearchAndDevelopmentExpense`. Use find_metrics to list both."
        )
