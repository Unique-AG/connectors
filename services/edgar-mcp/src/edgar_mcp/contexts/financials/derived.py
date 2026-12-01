"""Quarters and trailing twelve months no filing reports. Rules: README, "Derived figures"."""

from datetime import date
from datetime import timedelta
from itertools import pairwise
import math

from pydantic import BaseModel

from edgar_mcp.contexts.financials.facts_json import CompanyFactsJson
from edgar_mcp.contexts.financials.facts_json import Fact
from edgar_mcp.contexts.financials.facts_json import find_concept
from edgar_mcp.contexts.financials.periods import ANNUAL_FORMS
from edgar_mcp.contexts.financials.periods import concept_values
from edgar_mcp.contexts.financials.periods import FiscalPeriod
from edgar_mcp.contexts.financials.periods import holds_instants
from edgar_mcp.contexts.financials.periods import main_unit
from edgar_mcp.contexts.financials.periods import merge_concepts
from edgar_mcp.contexts.financials.periods import NOT_ADDITIVE
from edgar_mcp.contexts.financials.periods import PeriodType
from edgar_mcp.contexts.financials.periods import QUARTER_DAYS
from edgar_mcp.contexts.financials.periods import QUARTERLY_FORMS
from edgar_mcp.contexts.financials.periods import Reported
from edgar_mcp.contexts.financials.periods import YEAR_DAYS

# Six or nine months, as a 10-Q's second or third quarter reports them, and the three or six
# before. A retailer's 16-week first quarter makes its half year 28 weeks.
_YEAR_TO_DATE_DAYS = range(150, 301)
_EARLIER_YEAR_TO_DATE_DAYS = range(80, 230)
_NINE_MONTHS_DAYS = range(240, 301)
# A fiscal year and its nine months start on the same day; a few filers tag them days apart.
_SAME_START = timedelta(days=7)
# A quarter starts the day after the one before ends; a few filers tag it a day or two later.
_NEXT_START = timedelta(days=3)
_APPROXIMATE = "; approximate, as per-share figures do not add up exactly"
# Periods whose figures pick the concept that answers an alias, as in reported_values.
_RECENT_PERIODS = 5
# Two filings' figures for one period closer than this share are the same figure, rounded.
_SAME_FIGURE = 0.001


class _Difference(BaseModel):
    """A figure for a longer period less one for its start: a quarter no filing reports."""

    whole: Fact
    part: Fact


def quarterly_values(
    facts: CompanyFactsJson, *, concepts: list[str], periods: list[FiscalPeriod], count: int
) -> dict[date, Reported]:
    """Each quarter's figure by its end, as reported, or derived for the latest `count`."""
    wanted = {period.end for period in periods[: max(count, _RECENT_PERIODS)]}
    by_concept = {
        name: _quarters(facts, name=name, periods=periods, wanted=wanted) for name in concepts
    }
    return merge_concepts(concepts, by_concept, periods=periods)


def ttm_values(
    facts: CompanyFactsJson, *, concepts: list[str], quarters: list[FiscalPeriod], count: int
) -> dict[date, Reported]:
    """The trailing twelve months to each of the latest `count` quarters, by its end."""
    ends = quarters[: max(count, _RECENT_PERIODS)]
    in_windows = {quarter.end for quarter in quarters[: len(ends) + 3]}
    years = [
        quarter.model_copy(update={"fourth_quarter": False})
        for quarter in ends
        if quarter.fourth_quarter
    ]
    by_concept: dict[str, dict[date, Reported]] = {}
    for name in concepts:
        quarterly = _quarters(facts, name=name, periods=quarters, wanted=in_windows)
        annual = concept_values(facts, name=name, period_type=PeriodType.ANNUAL, periods=years)
        by_concept[name] = {}
        for index, quarter in enumerate(ends):
            window = quarters[index : index + 4]
            if (figure := _twelve_months(window, quarterly=quarterly, years=annual)) is not None:
                by_concept[name][quarter.end] = figure
    return merge_concepts(concepts, by_concept, periods=quarters)


def _twelve_months(
    window: list[FiscalPeriod], *, quarterly: dict[date, Reported], years: dict[date, Reported]
) -> Reported | None:
    """A balance at the window's end, a flow as its fiscal year or the sum of its four quarters."""
    end = window[0].end
    year = years.get(end)
    if year is not None and year.fact.start is not None:
        return year
    latest = quarterly.get(end)
    if latest is None or latest.fact.start is None or latest.concept.startswith("dei:"):
        return latest
    figures = [quarterly.get(quarter.end) for quarter in window]
    four = [figure for figure in figures if figure is not None]
    if (
        latest.unit in NOT_ADDITIVE
        or len(four) < 4
        or any(figure.unit != latest.unit for figure in four)
        or not all(_follows(later.fact, earlier.fact) for later, earlier in pairwise(four))
    ):
        return None
    first = four[-1].fact
    if first.start is None or (end - first.start).days not in YEAR_DAYS:
        return None
    ends = ", ".join(figure.fact.end.isoformat() for figure in reversed(four))
    parts = [part for figure in four for part in figure.parts or [figure.fact]]
    filings = ", ".join(dict.fromkeys(part.accn for part in sorted(parts, key=_filing)))
    return latest.model_copy(
        update={
            "fact": latest.fact.model_copy(
                update={"start": first.start, "val": sum(figure.fact.val for figure in four)}
            ),
            "reporters": 1,
            "derivation": f"sum of the 4 quarters ending {ends}, from the filings {filings}"
            + (_APPROXIMATE if "/shares" in latest.unit else ""),
            "parts": parts,
            "restated": any(figure.restated for figure in four),
        }
    )


def _follows(later: Fact, earlier: Fact) -> bool:
    """Whether `later` starts where `earlier` ends, at most two days left uncovered."""
    return later.start is not None and timedelta(0) <= later.start - earlier.end <= _NEXT_START


def _quarters(
    facts: CompanyFactsJson, *, name: str, periods: list[FiscalPeriod], wanted: set[date]
) -> dict[date, Reported]:
    """`name`'s quarters as reported, with those in `wanted` that no filing reports derived."""
    reported = concept_values(facts, name=name, period_type=PeriodType.QUARTERLY, periods=periods)
    concept = find_concept(facts, name)
    if concept is None or not concept.units or name.startswith("dei:") or holds_instants(concept):
        return reported
    # The main unit first; a period it can't derive, as before a change of currency, is derived
    # in another unit when both its parts are in that one.
    main = main_unit(concept.units)
    by_unit = {
        unit: durations
        for unit in sorted(concept.units, key=lambda unit: unit != main)
        if unit not in NOT_ADDITIVE
        and (durations := [fact for fact in concept.units[unit] if fact.start is not None])
    }
    derived = dict(reported)
    for period in periods:
        if period.end in reported or period.end not in wanted:
            continue
        for unit, durations in by_unit.items():
            difference = (
                _fourth_quarter(durations, end=period.end)
                if period.fourth_quarter
                else _quarter_from_year_to_date(durations, end=period.end)
            )
            if difference is not None:
                derived[period.end] = _derived_quarter(
                    difference,
                    name=name,
                    label=concept.label or name,
                    unit=unit,
                    durations=durations,
                )
                break
    return derived


def _derived_quarter(
    difference: _Difference, *, name: str, label: str, unit: str, durations: list[Fact]
) -> Reported:
    whole, part = difference.whole, difference.part
    return Reported(
        concept=name,
        label=label,
        unit=unit,
        fact=whole.model_copy(
            update={"start": part.end + timedelta(days=1), "val": whole.val - part.val}
        ),
        reporters=1,
        derivation=f"{_span(whole)} to {whole.end} − {_span(part)} to {part.end} from "
        f"{part.accn}" + (_APPROXIMATE if "/shares" in unit else ""),
        parts=[whole, part],
        restated=_differs_as_of(durations, latest=whole, day=part.filed)
        or _differs_as_of(durations, latest=part, day=whole.filed),
    )


def _differs_as_of(durations: list[Fact], *, latest: Fact, day: date) -> bool:
    """Whether `latest`'s period, as last filed by `day` or else as first filed, differs from it."""
    assert latest.start is not None, "only durations are derived"
    # The same start within `_SAME_START`, as `_fourth_quarter` accepts a nine months.
    versions = [
        fact
        for fact in durations
        if fact.end == latest.end
        and fact.start is not None
        and abs(fact.start - latest.start) <= _SAME_START
    ]
    by_then = [fact for fact in versions if fact.filed <= day]
    then = max(by_then, key=_filing) if by_then else min(versions, key=_filing)
    return not math.isclose(then.val, latest.val, rel_tol=_SAME_FIGURE)


def _filing(fact: Fact) -> tuple[date, str]:
    return fact.filed, fact.accn


def _quarter_from_year_to_date(durations: list[Fact], *, end: date) -> _Difference | None:
    """The 10-Q's six or nine months to `end`, less the previous 10-Q's from the same start."""
    to_date = [
        fact
        for fact in durations
        if fact.end == end and fact.form in QUARTERLY_FORMS and _days(fact) in _YEAR_TO_DATE_DAYS
    ]
    if not to_date:
        return None
    whole = _latest(to_date)
    earlier = [
        fact
        for fact in durations
        if fact.start == whole.start
        and fact.form in QUARTERLY_FORMS
        and fact.end < end
        and _days(fact) in _EARLIER_YEAR_TO_DATE_DAYS
        and (end - fact.end).days in QUARTER_DAYS
    ]
    return _Difference(whole=whole, part=_latest(earlier)) if earlier else None


def _fourth_quarter(durations: list[Fact], *, end: date) -> _Difference | None:
    """The 10-K's fiscal year to `end`, less the nine months to its third quarter."""
    years = [
        fact
        for fact in durations
        if fact.end == end and fact.form in ANNUAL_FORMS and _days(fact) in YEAR_DAYS
    ]
    if not years:
        return None
    whole = _latest(years)
    start = whole.start
    assert start is not None, "a fiscal year is a duration"
    nine_months = [
        fact
        for fact in durations
        if fact.start is not None
        and abs(fact.start - start) <= _SAME_START
        and _days(fact) in _NINE_MONTHS_DAYS
        and (end - fact.end).days in QUARTER_DAYS
    ]
    return _Difference(whole=whole, part=_latest(nine_months)) if nine_months else None


def _latest(facts: list[Fact]) -> Fact:
    """The figure for the latest period, as last filed."""
    return max(facts, key=lambda fact: (fact.end, fact.filed, fact.accn))


def _days(fact: Fact) -> int:
    assert fact.start is not None, "only durations are derived"
    return (fact.end - fact.start).days


def _span(fact: Fact) -> str:
    days = _days(fact)
    if days in YEAR_DAYS:
        return "fiscal year"
    return f"{round(days / 30.44)} months"
