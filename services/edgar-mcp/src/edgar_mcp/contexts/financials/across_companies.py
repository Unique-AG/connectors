"""One reported figure for every company that reports it, for one calendar period, ranked.

The SEC's frames hold one concept's figures for every company for a calendar period: each
company's figure is the one whose period best fits it, so a calendar year mixes fiscal years
ending in different months. An alias reads one frame per concept, and per company the first of
its concepts answers, as in `get_financials`.
"""

import asyncio
from datetime import date
from datetime import datetime
from datetime import UTC
from enum import StrEnum
import re

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import listed_companies
from edgar_mcp.contexts.financials.aliases import BANK_FEES_ONLY
from edgar_mcp.contexts.financials.aliases import concepts_for
from edgar_mcp.contexts.financials.aliases import INTEREST_INCOME
from edgar_mcp.contexts.financials.models import UnknownMetricError
from edgar_mcp.upstream import FrameFact
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

# A company's figure under a later concept of the alias that is this many times its figure
# under the first is the whole, and the first a part: a stray fact tagged with the wrong concept.
_PART_OF_WHOLE = 3

NET_INTEREST_INCOME = INTEREST_INCOME[1]


class Order(StrEnum):
    DESC = "desc"
    ASC = "asc"


class _Answer(BaseModel):
    concept: str
    fact: FrameFact


class RankedValue(BaseModel):
    title: str = Field(description="`Apple Inc. revenue, 2024-09-29 to 2025-09-27`.")
    rank: int = Field(description="1 for the first in the asked order.")
    company: CompanyRef = Field(description="The company.")
    concept: str = Field(description="The XBRL concept that answered, e.g. `us-gaap:Revenues`.")
    value: float = Field(description="In `unit`, unscaled: 478834000000 is $478.8B.")
    period_start: date | None = Field(
        description="The company's own period's start; null at a date."
    )
    period_end: date = Field(description="The company's own period's last day, or its date.")
    accession: str = Field(description="The accession number of the filing that reported it.")
    url: str = Field(description="That filing's index page on sec.gov.")


class MetricAcrossCompaniesResult(BaseModel):
    metric: str = Field(description="The metric as asked for.")
    period: str = Field(description="The calendar period as asked for, e.g. `CY2025`.")
    unit: str = Field(description="The unit of every value, e.g. `USD`.")
    values: list[RankedValue] = Field(description="The companies' figures, in the asked order.")
    companies_reporting: int = Field(
        description="Companies that reported it, banks left out; `limit` caps `values`."
    )
    reason: str | None = Field(
        description="`no_data`: no company reported the metric for this period in this unit."
    )
    notes: list[str] = Field(description="How to read the figures.")


async def get_metric_across_companies(
    *, upstream: Upstream, metric: str, period: str, unit: str, order: Order, limit: int
) -> MetricAcrossCompaniesResult:
    """The `limit` companies first in `order` by `metric` for the calendar `period`."""
    concepts = concepts_for(metric)
    if concepts is None:
        raise UnknownMetricError(metric)
    fees_only = [concept for concept in concepts if concept in BANK_FEES_ONLY]
    asked = concepts + ([NET_INTEREST_INCOME] if fees_only and len(concepts) > 1 else [])
    try:
        async with asyncio.TaskGroup() as group:
            requests = [
                group.create_task(upstream.frame(concept, unit=unit, period=period))
                for concept in asked
            ]
    except* UpstreamError as failures:
        raise failures.exceptions[0] from None
    frames = [request.result() for request in requests]
    by_concept = {
        concept: {fact.cik: fact for fact in frame.value.data}
        for concept, frame in zip(asked, frames, strict=True)
        if frame is not None
    }
    interest = by_concept.pop(NET_INTEREST_INCOME, {})
    answers: dict[int, _Answer] = {}
    replaced = 0
    for concept in concepts:
        for cik, fact in by_concept.get(concept, {}).items():
            if cik not in answers:
                answers[cik] = _Answer(concept=concept, fact=fact)
            elif abs(fact.val) >= _PART_OF_WHOLE * abs(answers[cik].fact.val):
                answers[cik] = _Answer(concept=concept, fact=fact)
                replaced += 1
    banks = [
        cik
        for cik, answer in answers.items()
        if answer.concept in BANK_FEES_ONLY
        and cik in interest
        and interest[cik].val > answer.fact.val
    ]
    for cik in banks:
        del answers[cik]
    ranked = sorted(
        answers.values(), key=lambda answer: answer.fact.val, reverse=order is Order.DESC
    )
    listed = await listed_companies(upstream=upstream) if ranked else {}
    values = [
        _ranked(rank, answer=answer, metric=metric, listed=listed.get(answer.fact.cik))
        for rank, answer in enumerate(ranked[:limit], start=1)
    ]
    return MetricAcrossCompaniesResult(
        metric=metric,
        period=period,
        unit=unit,
        values=values,
        companies_reporting=len(answers),
        reason=None if answers else "no_data",
        notes=_notes(
            _Counts(
                period=period,
                unit=unit,
                by_concept={concept: len(by_concept.get(concept, {})) for concept in concepts},
                answered={
                    concept: sum(1 for answer in answers.values() if answer.concept == concept)
                    for concept in concepts
                },
                replaced=replaced,
                banks=len(banks),
                filing_open=_filings_still_open(period, today=datetime.now(UTC).date()),
            )
        ),
    )


def _ranked(rank: int, *, answer: _Answer, metric: str, listed: CompanyRef | None) -> RankedValue:
    fact = answer.fact
    company = listed or CompanyRef(cik=fact.cik, name=fact.entity_name, ticker=None)
    period = (
        f"{fact.start.isoformat()} to {fact.end.isoformat()}"
        if fact.start
        else f"at {fact.end.isoformat()}"
    )
    folder = fact.accn.replace("-", "")
    return RankedValue(
        title=f"{company.name} {metric}, {period}",
        rank=rank,
        company=company,
        concept=answer.concept,
        value=fact.val,
        period_start=fact.start,
        period_end=fact.end,
        accession=fact.accn,
        url=f"https://www.sec.gov/Archives/edgar/data/{fact.cik}/{folder}/{fact.accn}-index.htm",
    )


class _Counts(BaseModel):
    period: str
    unit: str
    by_concept: dict[str, int]
    answered: dict[str, int]
    replaced: int
    banks: int
    filing_open: bool


def _notes(counts: _Counts) -> list[str]:
    if not any(counts.by_concept.values()):
        return [
            f"No company reported it for {counts.period} in {counts.unit}. A balance-sheet "
            "figure is at an instant: ask for a period ending in `I`, such as `CY2025Q4I`; a "
            "flow is over a period, such as `CY2025` or `CY2025Q3`. find_metrics with a company "
            "shows its units."
        ]
    notes = [
        f"The SEC fits each company's own period to {counts.period}: a fiscal year ending from "
        "late June of that year to late June of the next counts, so the figures mix periods "
        "ending in different months. Each value's period_start and period_end are the "
        "company's own.",
        "Answered by "
        + "; ".join(
            f"{concept} for {count} companies"
            for concept, count in counts.answered.items()
            if count
        )
        + ". Per company, the first of these concepts that it reported answers.",
    ]
    if counts.replaced:
        notes.append(
            f"For {_companies(counts.replaced)}, a later concept's figure at least "
            f"{_PART_OF_WHOLE} times the first's answers instead: the first held a part, tagged "
            "with the wrong concept."
        )
    if counts.banks:
        notes.append(
            f"Left out as banks and others whose interest income exceeds contract revenue: "
            f"{_companies(counts.banks)}."
        )
    if counts.filing_open:
        notes.append(
            f"Filings for {counts.period} are still due, so companies that have not filed yet "
            "are missing from the ranking."
        )
    return notes


def _filings_still_open(period: str, *, today: date) -> bool:
    match = re.fullmatch(r"CY(\d{4})(?:Q([1-4]))?I?", period)
    assert match, f"Unexpected calendar period {period}"
    year, quarter = int(match[1]), match[2]
    if quarter is None:
        return today <= date(year + 1, 9, 30)
    deadline_year, deadline_month = divmod(year * 12 + int(quarter) * 3 + 3, 12)
    return today < date(deadline_year, deadline_month + 1, 1)


def _companies(count: int) -> str:
    return f"{count} {'company' if count == 1 else 'companies'}"
