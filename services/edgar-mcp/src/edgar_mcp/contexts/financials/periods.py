"""Which facts make a company's figures. Rules: README, "How get_financials picks a figure"."""

from collections import Counter
from collections import defaultdict
from collections.abc import Mapping
from datetime import date
from datetime import timedelta
from enum import StrEnum

from pydantic import BaseModel

from edgar_mcp.contexts.financials.aliases import holds_parts
from edgar_mcp.contexts.financials.aliases import is_whole_of
from edgar_mcp.contexts.financials.facts_json import CompanyFactsJson
from edgar_mcp.contexts.financials.facts_json import Concept
from edgar_mcp.contexts.financials.facts_json import Fact
from edgar_mcp.contexts.financials.facts_json import find_concept


class PeriodType(StrEnum):
    ANNUAL = "annual"
    QUARTERLY = "quarterly"
    TTM = "ttm"


ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A", "40-F", "40-F/A"})
QUARTERLY_FORMS = frozenset({"10-Q", "10-Q/A"})
_FORMS = {PeriodType.ANNUAL: ANNUAL_FORMS, PeriodType.QUARTERLY: QUARTERLY_FORMS}
# 52- and 53-week years and quarters included.
# Some retailers' first quarter is 16 weeks.
YEAR_DAYS = range(350, 381)
QUARTER_DAYS = range(80, 121)
# Units whose figures don't add up across periods, so none is derived from others.
NOT_ADDITIVE = frozenset({"shares", "pure"})
PERIOD_DAYS = {PeriodType.ANNUAL: YEAR_DAYS, PeriodType.QUARTERLY: QUARTER_DAYS}
# A fiscal year end is a fourth quarter when a 10-Q quarter ended this close before it, so a
# company that files no 10-Qs, such as a foreign filer, has no quarters.
_LAST_10_Q_BEFORE_YEAR_END = timedelta(days=300)
# An end with fewer of a filing's facts than this share of its most reported end is a stray
# fact rather than the filing's period.
_SHARE_FOR_PERIOD = 0.2
# The latest periods in which a concept with a single figure is a stray.
_RECENT_PERIODS = 5
# Its instants are as of a filing's cover date, not a period's end.
_COVER_TAXONOMY = "dei"


class FiscalPeriod(BaseModel):
    """A fiscal year or quarter of the company, and the filing that last reported it."""

    end: date
    accession: str
    # The filing reports it as its own period, not as an earlier year it repeats.
    own: bool
    # A fiscal year's end, standing for its fourth quarter, which no 10-Q covers.
    fourth_quarter: bool = False


class Reported(BaseModel):
    """One fiscal period's figure, as last reported."""

    concept: str
    label: str
    unit: str
    fact: Fact
    # How many filings reported this period; more than one means the latest one's figure.
    reporters: int
    # How it was computed, when no filing reports it as such.
    derivation: str | None = None
    # The reported figures a derived one is computed from.
    parts: list[Fact] = []
    # A later filing restated one of `parts` but not the others, so they cover different things.
    restated: bool = False


def fiscal_periods(facts: CompanyFactsJson, *, period_type: PeriodType) -> list[FiscalPeriod]:
    """The fiscal years, or the quarters with each year's fourth, newest first. Rules: README."""
    if period_type is PeriodType.ANNUAL:
        return _own_periods(facts, period_type=PeriodType.ANNUAL)
    quarters = _own_periods(facts, period_type=PeriodType.QUARTERLY)
    ends = {quarter.end for quarter in quarters}
    fourth = [
        year.model_copy(update={"fourth_quarter": True})
        for year in _own_periods(facts, period_type=PeriodType.ANNUAL)
        if year.end not in ends
        and any(timedelta(0) < year.end - end <= _LAST_10_Q_BEFORE_YEAR_END for end in ends)
    ]
    return sorted(quarters + fourth, key=lambda period: period.end, reverse=True)


def _own_periods(facts: CompanyFactsJson, *, period_type: PeriodType) -> list[FiscalPeriod]:
    """The fiscal years or 10-Q quarters, newest first. Rules: README, "Fiscal periods"."""
    ends_in_filing: dict[str, Counter[date]] = defaultdict(Counter)
    filed: dict[str, date] = {}
    for taxonomy, concepts in facts.facts.items():
        if taxonomy == _COVER_TAXONOMY:
            continue
        for concept in concepts.values():
            for rows in concept.units.values():
                for fact in rows:
                    if _is_duration_of(fact, period_type) and fact.end <= fact.filed:
                        ends_in_filing[fact.accn][fact.end] += 1
                        filed[fact.accn] = fact.filed
    own: dict[date, tuple[date, str]] = {}
    for accession, ends in ends_in_filing.items():
        floor = max(ends.values()) * _SHARE_FOR_PERIOD
        end = max(candidate for candidate, count in ends.items() if count >= floor)
        if end not in own or (filed[accession], accession) > own[end]:
            own[end] = (filed[accession], accession)
    periods = {
        end: FiscalPeriod(end=end, accession=accession, own=True)
        for end, (_, accession) in own.items()
    }
    reporters: dict[date, set[str]] = defaultdict(set)
    for accession, ends in ends_in_filing.items():
        for end in ends:
            reporters[end].add(accession)
    days = PERIOD_DAYS[period_type]
    for end in sorted(reporters, reverse=True):
        later = min((counted for counted in periods if counted > end), default=None)
        earlier = max((counted for counted in own if counted < end), default=None)
        if (
            end not in periods
            and len(reporters[end]) >= 2
            and later is not None
            and (later - end).days in days
            and (earlier is None or (end - earlier).days >= days.start)
        ):
            latest = max(reporters[end], key=lambda accession: (filed[accession], accession))
            periods[end] = FiscalPeriod(end=end, accession=latest, own=False)
    return sorted(periods.values(), key=lambda period: period.end, reverse=True)


def reported_values(
    facts: CompanyFactsJson,
    *,
    concepts: list[str],
    period_type: PeriodType,
    periods: list[FiscalPeriod],
) -> dict[date, Reported]:
    """Each period's figure by its end, given every fiscal period newest first. Rules: README."""
    by_concept = {
        name: concept_values(facts, name=name, period_type=period_type, periods=periods)
        for name in concepts
    }
    return merge_concepts(concepts, by_concept, periods=periods)


def merge_concepts(
    concepts: list[str],
    by_concept: Mapping[str, dict[date, Reported]],
    *,
    periods: list[FiscalPeriod],
) -> dict[date, Reported]:
    """One figure per period from each concept's: README, "Which concept answers"."""
    answering = [name for name in concepts if by_concept[name]]
    if not answering:
        return {}
    latest = max(end for name in answering for end in by_concept[name])
    recent = {period.end for period in periods[:_RECENT_PERIODS]}
    candidates = [name for name in answering if latest in by_concept[name]]
    primary = next(
        (name for name in candidates if len(recent & by_concept[name].keys()) > 1),
        candidates[0],
    )
    values = dict(by_concept[primary])
    for name in answering:
        for end, figure in by_concept[name].items():
            values.setdefault(end, figure)
    if holds_parts(concepts):
        return {
            end: _whole(figure, end=end, concepts=concepts, by_concept=by_concept)
            for end, figure in values.items()
        }
    return values


def _whole(
    figure: Reported,
    *,
    end: date,
    concepts: list[str],
    by_concept: Mapping[str, dict[date, Reported]],
) -> Reported:
    """`figure`, or a later concept's for its period that holds the whole `figure` is a part of."""
    for name in concepts[concepts.index(figure.concept) + 1 :]:
        later = by_concept[name].get(end)
        if later and later.unit == figure.unit and is_whole_of(figure.fact.val, later.fact.val):
            figure = later
    return figure


def concept_values(
    facts: CompanyFactsJson, *, name: str, period_type: PeriodType, periods: list[FiscalPeriod]
) -> dict[date, Reported]:
    """`name`'s figure per period: the latest filing's, in the main unit where the period has it."""
    concept = find_concept(facts, name)
    if concept is None or not concept.units:
        return {}
    ends = {period.end for period in periods}
    fourth = {period.end for period in periods if period.fourth_quarter}
    period_of_filing = {period.accession: period.end for period in periods if period.own}
    instants = holds_instants(concept)
    by_period: dict[date, dict[str, list[Fact]]] = defaultdict(lambda: defaultdict(list))
    for unit, rows in concept.units.items():
        for fact in rows:
            period = _period_of(
                fact,
                period_type=period_type,
                ends=ends,
                fourth=fourth,
                period_of_filing=period_of_filing,
                cover=name.startswith(f"{_COVER_TAXONOMY}:"),
                instants=instants,
            )
            if period is not None:
                by_period[period][unit].append(fact)
    main = main_unit(concept.units)
    values: dict[date, Reported] = {}
    for period, units in by_period.items():
        unit = main if main in units else main_unit(units)
        reports = units[unit]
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
    fourth: set[date],
    period_of_filing: dict[str, date],
    cover: bool,
    instants: bool,
) -> date | None:
    """The fiscal period `fact` reports, or None. A cover-page figure is its filing's period's."""
    if cover:
        return period_of_filing.get(fact.accn)
    if fact.end not in ends or (fact.start is None and not instants):
        return None
    if fact.end in fourth:
        return fact.end if _is_fourth_quarter(fact) else None
    if fact.start is None:
        return fact.end if fact.form in _FORMS[period_type] else None
    return fact.end if _is_duration_of(fact, period_type) else None


def _is_fourth_quarter(fact: Fact) -> bool:
    """A balance at a fiscal year's end from its 10-K, or the rare 3 months to it a 10-K reports."""
    if fact.start is None:
        return fact.form in ANNUAL_FORMS
    return (fact.end - fact.start).days in QUARTER_DAYS


def holds_instants(concept: Concept) -> bool:
    """Whether most of its figures are at a date, as a balance is: a flow's instant is mistagged."""
    facts = [fact for rows in concept.units.values() for fact in rows]
    return 2 * sum(fact.start is None for fact in facts) > len(facts)


def main_unit(units: Mapping[str, list[Fact]]) -> str:
    """The unit with the latest figure, then the most: a foreign filer may use two currencies."""
    return max(
        units,
        key=lambda unit: (
            max((fact.end for fact in units[unit]), default=date.min),
            len(units[unit]),
        ),
    )


def _is_duration_of(fact: Fact, period_type: PeriodType) -> bool:
    return (
        fact.start is not None
        and fact.form in _FORMS[period_type]
        and (fact.end - fact.start).days in PERIOD_DAYS[period_type]
    )
