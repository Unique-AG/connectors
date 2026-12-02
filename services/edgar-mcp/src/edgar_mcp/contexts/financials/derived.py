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
# Filers present figures rounded, to the million at most.
_LARGEST_ROUNDING = 1_000_000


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
    quarterly = {
        name: _quarters(facts, name=name, periods=quarters, wanted=in_windows) for name in concepts
    }
    annual = {
        name: concept_values(facts, name=name, period_type=PeriodType.ANNUAL, periods=years)
        for name in concepts
    }
    by_concept = {
        name: _windows(
            facts, ends=ends, quarters=quarters, quarterly=quarterly[name], years=annual[name]
        )
        for name in concepts
    }
    merged = merge_concepts(concepts, by_concept, periods=quarters)
    if all(quarter.end in merged for quarter in ends):
        return merged
    # A company that changed concept inside a window has the whole window under neither: the
    # quarters and years as merged across concepts, as quarterly answers show them, sum it.
    across = _windows(
        facts,
        ends=ends,
        quarters=quarters,
        quarterly=merge_concepts(concepts, quarterly, periods=quarters),
        years=merge_concepts(concepts, annual, periods=quarters),
    )
    return merged | {end: figure for end, figure in across.items() if end not in merged}


def _windows(
    facts: CompanyFactsJson,
    *,
    ends: list[FiscalPeriod],
    quarters: list[FiscalPeriod],
    quarterly: dict[date, Reported],
    years: dict[date, Reported],
) -> dict[date, Reported]:
    """The trailing twelve months to each of `ends` that `quarterly` and `years` answer."""
    return {
        quarter.end: figure
        for index, quarter in enumerate(ends)
        if (
            figure := _twelve_months(
                facts, window=quarters[index : index + 4], quarterly=quarterly, years=years
            )
        )
        is not None
    }


def _twelve_months(
    facts: CompanyFactsJson,
    *,
    window: list[FiscalPeriod],
    quarterly: dict[date, Reported],
    years: dict[date, Reported],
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
    names = list(dict.fromkeys(figure.concept for figure in reversed(four)))
    tagged = f", reported as {' then '.join(names)}" if len(names) > 1 else ""
    return latest.model_copy(
        update={
            "fact": latest.fact.model_copy(
                update={"start": first.start, "val": sum(figure.fact.val for figure in four)}
            ),
            "reporters": 1,
            "derivation": f"sum of the 4 quarters ending {ends}, from the filings {filings}"
            + tagged
            + (_APPROXIMATE if "/shares" in latest.unit else ""),
            "parts": parts,
            "restated": any(figure.restated for figure in four)
            or _disagrees_with_year_to_date(facts, four=four),
        }
    )


def _disagrees_with_year_to_date(facts: CompanyFactsJson, *, four: list[Reported]) -> bool:
    """Whether the quarters inside the latest's six or nine months sum to other than that year to
    date, as last filed under any concept the quarters come from: a 10-Q can restate the year to
    date without restating the quarters before it.
    """
    latest = four[0]
    if "/shares" in latest.unit:
        return False
    return any(
        _disagrees(whole, four=four)
        for name in dict.fromkeys(figure.concept for figure in four)
        if (whole := _year_to_date(facts, name=name, unit=latest.unit, end=latest.fact.end))
        is not None
    )


def _year_to_date(facts: CompanyFactsJson, *, name: str, unit: str, end: date) -> Fact | None:
    """`name`'s six or nine months to `end` from a 10-Q, as last filed."""
    concept = find_concept(facts, name)
    if concept is None:
        return None
    to_date = [
        fact
        for fact in concept.units.get(unit, [])
        if fact.end == end
        and fact.start is not None
        and fact.form in QUARTERLY_FORMS
        and _days(fact) in _YEAR_TO_DATE_DAYS
    ]
    return max(to_date, key=_filing) if to_date else None


def _disagrees(whole: Fact, *, four: list[Reported]) -> bool:
    assert whole.start is not None, "a year to date is a duration"
    inside = [
        figure.fact
        for figure in four
        if figure.fact.start is not None and figure.fact.start >= whole.start - _NEXT_START
    ]
    # Only quarters that cover the year to date from its start compare with it.
    first = inside[-1].start if inside else None
    if first is None or abs(first - whole.start) > _NEXT_START:
        return False
    total = sum(fact.val for fact in inside)
    # Each figure is rounded as presented, so it can be off by half its own rounding unit.
    allowance = sum(_rounding(fact.val) for fact in [whole, *inside]) / 2
    return not math.isclose(total, whole.val, rel_tol=_SAME_FIGURE, abs_tol=allowance)


def _rounding(value: float) -> int:
    """The largest power of ten, up to a million, that `value` is a whole multiple of: the most it
    can have been rounded to as presented.
    """
    unit = 1
    while unit < _LARGEST_ROUNDING and value.is_integer() and int(value) % (unit * 10) == 0:
        unit *= 10
    return unit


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
    assert whole.start is not None, "only durations are derived"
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
        restated=_differs_as_of(durations, latest=whole, day=part.filed, start=whole.start)
        or _differs_as_of(durations, latest=part, day=whole.filed, start=whole.start),
    )


def _differs_as_of(durations: list[Fact], *, latest: Fact, day: date, start: date) -> bool:
    """Whether `latest`'s period, as last filed by `day` or else as first filed, differs from it.
    Its versions start within `_SAME_START` of `start`, the fiscal year's, as `_fourth_quarter`
    accepts a nine months: two versions tagged days apart on either side of it are one period.
    """
    versions = [
        fact
        for fact in durations
        if fact.end == latest.end
        and fact.start is not None
        and abs(fact.start - start) <= _SAME_START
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
