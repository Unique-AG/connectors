"""Which reported facts make a company's annual or quarterly figures.

A company's fiscal periods are the ones its own filings cover: each 10-K's latest annual period,
each 10-Q's latest quarter. Figures are aligned to those, so a metric the company stopped
reporting under a concept shows as a gap, not as an old year standing in for a recent one.

A figure is reported once by every filing that covers its period, so each period keeps the
latest filed: a restatement replaces the original, and a 10-K's repeat of earlier years carries
that 10-K's link.
"""

from collections import Counter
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
# Some retailers' first quarter is 16 weeks.
_DAYS = {PeriodType.ANNUAL: range(350, 381), PeriodType.QUARTERLY: range(80, 121)}
# An end with fewer of a filing's facts than this share of its most reported end is a stray
# fact rather than the filing's period.
_SHARE_FOR_PERIOD = 0.2
# Its instants are as of a filing's cover date, not a period's end.
_COVER_TAXONOMY = "dei"


class FiscalPeriod(BaseModel):
    """A fiscal year or quarter of the company, and the filing that last reported it."""

    end: date
    accession: str
    # The filing reports it as its own period, not as an earlier year it repeats.
    own: bool


class Reported(BaseModel):
    """One fiscal period's figure, as last reported."""

    concept: str
    label: str
    unit: str
    fact: Fact
    # How many filings reported this period; more than one means the latest one's figure.
    reporters: int


def fiscal_periods(facts: CompanyFactsJson, *, period_type: PeriodType) -> list[FiscalPeriod]:
    """The company's fiscal years or quarters, newest first.

    Each filing's own period is its latest end, never after it was filed, among those that carry
    a real share of its facts: a stray fact, such as a dividend declared for a later quarter or a
    calendar-year benefit cost, does not make a period. Before the first filing with its own
    period, which is where XBRL starts, a period that at least two filings repeat counts too.
    Each period's filing is the latest that has it as its own, or else the latest to report it.
    """
    ends_in_filing: dict[str, Counter[date]] = defaultdict(Counter)
    filed: dict[str, date] = {}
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
                    if fact.end <= fact.filed:
                        ends_in_filing[fact.accn][fact.end] += 1
                        filed[fact.accn] = fact.filed
    own: dict[date, tuple[date, str]] = {}
    for accession, ends in ends_in_filing.items():
        floor = max(ends.values()) * _SHARE_FOR_PERIOD
        end = max(candidate for candidate, count in ends.items() if count >= floor)
        if end not in own or (filed[accession], accession) > own[end]:
            own[end] = (filed[accession], accession)
    first_own = min(own, default=date.max)
    periods = [
        FiscalPeriod(end=end, accession=accession, own=True) for end, (_, accession) in own.items()
    ]
    for end, reports in reporters.items():
        if end < first_own and len({fact.accn for fact in reports}) >= 2:
            latest = max(reports, key=lambda fact: (fact.filed, fact.accn))
            periods.append(FiscalPeriod(end=end, accession=latest.accn, own=False))
    return sorted(periods, key=lambda period: period.end, reverse=True)


def reported_values(
    facts: CompanyFactsJson,
    *,
    concepts: list[str],
    period_type: PeriodType,
    periods: list[FiscalPeriod],
) -> dict[date, Reported]:
    """Each of `periods`' figure, by the period's end. The concept that answers the latest
    period is the company's own for this metric and answers every period it has; the others,
    in order, fill only the periods it lacks. So a company that moved to another concept is
    answered across the move, and a stray fact under an earlier concept in the list does not
    replace one year's figure.
    """
    ends = {period.end for period in periods}
    period_of_filing = {period.accession: period.end for period in periods if period.own}
    by_concept = {
        name: _concept_values(
            facts,
            name=name,
            period_type=period_type,
            ends=ends,
            period_of_filing=period_of_filing,
        )
        for name in concepts
    }
    answering = [name for name in concepts if by_concept[name]]
    if not answering:
        return {}
    latest = max(end for name in answering for end in by_concept[name])
    primary = next(name for name in answering if latest in by_concept[name])
    values = dict(by_concept[primary])
    for name in answering:
        for end, figure in by_concept[name].items():
            values.setdefault(end, figure)
    return values


def _concept_values(
    facts: CompanyFactsJson,
    *,
    name: str,
    period_type: PeriodType,
    ends: set[date],
    period_of_filing: dict[str, date],
) -> dict[date, Reported]:
    """The periods `name` reports, each with its latest filing's figure."""
    concept = find_concept(facts, name)
    if concept is None or not concept.units:
        return {}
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
    return {
        period: Reported(
            concept=name,
            label=concept.label or name,
            unit=unit,
            fact=max(reports, key=lambda fact: (fact.filed, fact.accn)),
            reporters=len({fact.accn for fact in reports}),
        )
        for period, reports in by_period.items()
    }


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
