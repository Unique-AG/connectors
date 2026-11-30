"""Which reported facts make a company's annual or quarterly figures.

A company's fiscal periods are the ones its own filings cover: each 10-K's latest annual period,
each 10-Q's latest quarter. Figures are aligned to those, so a metric the company stopped
reporting under a concept shows as a gap, not as an old year standing in for a recent one.

A figure is reported once by every filing that covers its period, so each period keeps the
latest filed: a restatement replaces the original, and a 10-K's repeat of earlier years carries
that 10-K's link.
"""

from collections import defaultdict
from datetime import date
from enum import StrEnum

from pydantic import BaseModel

from edgar_mcp.contexts.financials.facts_json import CompanyFactsJson
from edgar_mcp.contexts.financials.facts_json import Concept
from edgar_mcp.contexts.financials.facts_json import Fact
from edgar_mcp.contexts.financials.facts_json import find_concept


class PeriodType(StrEnum):
    ANNUAL = "annual"
    QUARTERLY = "quarterly"


_FORMS = {
    PeriodType.ANNUAL: frozenset(
        {"10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A", "40-F", "40-F/A"}
    ),
    PeriodType.QUARTERLY: frozenset({"10-Q", "10-Q/A"}),
}
# 52- and 53-week years and quarters included.
_DAYS = {PeriodType.ANNUAL: range(350, 381), PeriodType.QUARTERLY: range(80, 101)}
# Its instants are as of a filing's cover date, not a period's end.
_COVER_TAXONOMY = "dei"


class FiscalPeriod(BaseModel):
    """A fiscal year or quarter of the company, and the filing that last reported it."""

    end: date
    accession: str


class Reported(BaseModel):
    """One fiscal period's figure, as last reported."""

    concept: str
    label: str
    unit: str
    fact: Fact
    # How many filings reported this period; more than one means the latest one's figure.
    reporters: int


def fiscal_periods(facts: CompanyFactsJson, *, period_type: PeriodType) -> list[FiscalPeriod]:
    """The company's fiscal years or quarters, newest first. A period is one when it is some
    filing's latest period of that kind, or when at least two filings report it, as later 10-Ks
    repeat earlier years. A one-off period in a single filing, such as a pro forma year, is not.
    Each period's filing is the latest that has it as its own, or else the latest to report it.
    """
    latest_in_filing: dict[str, Fact] = {}
    reporters: dict[date, list[Fact]] = defaultdict(list)
    for taxonomy, concepts in facts.facts.items():
        if taxonomy == _COVER_TAXONOMY:
            continue
        for concept in concepts.values():
            for rows in concept.units.values():
                for fact in rows:
                    if not _is_duration_of(fact, period_type):
                        continue
                    reporters[fact.end].append(fact)
                    known = latest_in_filing.get(fact.accn)
                    if known is None or fact.end > known.end:
                        latest_in_filing[fact.accn] = fact
    own: dict[date, list[Fact]] = defaultdict(list)
    for fact in latest_in_filing.values():
        own[fact.end].append(fact)
    periods: list[FiscalPeriod] = []
    for end, reports in reporters.items():
        if end not in own and len({fact.accn for fact in reports}) < 2:
            continue
        filing = max(own.get(end) or reports, key=lambda fact: (fact.filed, fact.accn))
        periods.append(FiscalPeriod(end=end, accession=filing.accn))
    return sorted(periods, key=lambda period: period.end, reverse=True)


def reported_values(
    facts: CompanyFactsJson,
    *,
    concepts: list[str],
    period_type: PeriodType,
    periods: list[FiscalPeriod],
) -> dict[date, Reported]:
    """Each of `periods`' figure, by the period's end, from the first of `concepts` that
    reports it. Resolving per period matters: a company that moved to another concept would
    otherwise stop at the year it moved.
    """
    ends = {period.end for period in periods}
    period_of_filing = {period.accession: period.end for period in periods}
    values: dict[date, Reported] = {}
    for name in concepts:
        concept = find_concept(facts, name)
        if concept is None or not concept.units:
            continue
        unit, rows = _main_unit(concept)
        by_period: dict[date, list[Fact]] = defaultdict(list)
        for fact in rows:
            period = _period_of(
                fact,
                period_type=period_type,
                ends=ends,
                period_of_filing=period_of_filing,
                cover=name.startswith(f"{_COVER_TAXONOMY}:"),
            )
            if period is not None:
                by_period[period].append(fact)
        for period, reports in by_period.items():
            if period not in values:
                values[period] = Reported(
                    concept=name,
                    label=concept.label or name,
                    unit=unit,
                    fact=max(reports, key=lambda fact: (fact.filed, fact.accn)),
                    reporters=len({fact.accn for fact in reports}),
                )
    return values


def reports_any(facts: CompanyFactsJson, concepts: list[str]) -> bool:
    return any(find_concept(facts, concept) is not None for concept in concepts)


def _period_of(
    fact: Fact,
    *,
    period_type: PeriodType,
    ends: set[date],
    period_of_filing: dict[str, date],
    cover: bool,
) -> date | None:
    """The fiscal period `fact` reports, or None for one of another kind or outside `ends`. A
    cover-page figure, such as shares outstanding, belongs to its filing's period.
    """
    if cover:
        return period_of_filing.get(fact.accn) if fact.form in _FORMS[period_type] else None
    if fact.end not in ends:
        return None
    if fact.start is None:
        return fact.end if fact.form in _FORMS[period_type] else None
    return fact.end if _is_duration_of(fact, period_type) else None


def _main_unit(concept: Concept) -> tuple[str, list[Fact]]:
    """The unit with the latest figure: a foreign filer may report a concept in its own currency
    and, for a while, in dollars too.
    """
    return max(
        concept.units.items(),
        key=lambda unit: (max((fact.end for fact in unit[1]), default=date.min), len(unit[1])),
    )


def _is_duration_of(fact: Fact, period_type: PeriodType) -> bool:
    return (
        fact.start is not None
        and fact.form in _FORMS[period_type]
        and (fact.end - fact.start).days in _DAYS[period_type]
    )
