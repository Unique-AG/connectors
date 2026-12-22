"""Every company's figure for one calendar period, ranked, from the SEC's frames.

Rules: README, "How get_metric_across_companies picks a figure".
"""

import asyncio
from collections.abc import Collection
from datetime import date
from datetime import datetime
from datetime import UTC
from enum import StrEnum
import heapq
import math
import re

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import listed_companies
from edgar_mcp.contexts.financials.aliases import BANK_FEES_ONLY
from edgar_mcp.contexts.financials.aliases import concepts_for
from edgar_mcp.contexts.financials.aliases import holds_parts
from edgar_mcp.contexts.financials.aliases import is_scale_slip
from edgar_mcp.contexts.financials.aliases import is_whole_of
from edgar_mcp.contexts.financials.aliases import METRIC_ALIASES
from edgar_mcp.contexts.financials.facts_json import parse_company_facts
from edgar_mcp.contexts.financials.get_financials import period_figure
from edgar_mcp.contexts.financials.models import UnknownMetricError
from edgar_mcp.contexts.financials.periods import PeriodType
from edgar_mcp.contexts.financials.periods import Reported
from edgar_mcp.persistence import Persistence
from edgar_mcp.shared import seconds_left
from edgar_mcp.upstream import FrameFact
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

# The SEC builds no frame for an IFRS concept.
_IFRS = "ifrs-full:"
# Proxies tag net income a thousand or a million times off; README, "Net income rescaled".
_RESCALED_BY_PROXIES = frozenset(METRIC_ALIASES["net_income"])
# Two figures this close are one, rounded.
_SAME_FIGURE = 0.001
# Checking stops with this many seconds of the call left, so the answer still arrives in time.
_SECONDS_KEPT = 3.0
_PERIOD = re.compile(r"CY(\d{4})(?:Q([1-4]))?(I?)")


class Order(StrEnum):
    DESC = "desc"
    ASC = "asc"


class _Unchecked(StrEnum):
    NO_LOAD = "as company facts are not loaded yet"
    NOT_LOADED = "not in the loaded company facts"
    NO_FIGURE = "with no 10-K, 10-Q, 20-F or 40-F figure for that period"
    OTHER_UNIT = "whose reports use another unit"
    OUT_OF_TIME = "left when the time to check ran out"


class _Answer(BaseModel):
    cik: int
    entity_name: str
    concept: str
    start: date | None
    end: date
    val: float
    accession: str
    derivation: str | None = None
    checked: bool = False
    unchecked: _Unchecked | None = None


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
    checked: bool = Field(description="Whether it is get_financials' figure; false: the frame's.")
    derived: bool = Field(
        description="Computed here from reported figures, as `derivation` says: no filing "
        "reports it as such, and `accession` is the filing of the longer period."
    )
    derivation: str | None = Field(
        description="How a derived figure was computed, e.g. `9 months to 2026-06-27 − 6 months "
        "to 2026-03-28 from 0000320193-26-000010`; null for a reported one."
    )


class MetricAcrossCompaniesResult(BaseModel):
    metric: str = Field(description="The metric as asked for.")
    period: str = Field(description="The calendar period as asked for, e.g. `CY2025`.")
    unit: str = Field(description="The unit of every value, e.g. `USD`.")
    values: list[RankedValue] = Field(description="The companies' figures, in the asked order.")
    companies_reporting: int = Field(
        description="Companies the frames hold a figure for; `limit` caps `values`."
    )
    reason: str | None = Field(
        description="`no_data`: no company reported the metric for this period in this unit."
    )
    notes: list[str] = Field(description="How to read the figures.")


async def get_metric_across_companies(
    *,
    upstream: Upstream,
    persistence: Persistence,
    metric: str,
    period: str,
    unit: str,
    order: Order,
    limit: int,
) -> MetricAcrossCompaniesResult:
    """The `limit` companies first in `order` by `metric` for the calendar `period`."""
    all_concepts = concepts_for(metric)
    if all_concepts is None:
        raise UnknownMetricError(metric)
    concepts = [concept for concept in all_concepts if not concept.startswith(_IFRS)]
    frames = await _frames(upstream, concepts=concepts, unit=unit, period=period)
    listed = await listed_companies(upstream=upstream) if frames else {}
    merged = _merge(concepts, frames, listed=listed.keys())
    positive_only = order is Order.ASC and holds_parts(concepts)
    candidates = [answer for answer in merged.answers if not positive_only or answer.val > 0]
    candidates.sort(key=lambda answer: answer.val, reverse=order is Order.DESC)
    load = await persistence.company_facts.last_load()
    walk = await _check_from_the_top(
        candidates,
        persistence=persistence if load.loaded_file_modified_at else None,
        concepts=concepts,
        period=period,
        unit=unit,
        order=order,
        limit=limit,
        positive_only=positive_only,
    )
    return MetricAcrossCompaniesResult(
        metric=metric,
        period=period,
        unit=unit,
        values=[
            _ranked(rank, answer=answer, metric=metric, listed=listed.get(answer.cik))
            for rank, answer in enumerate(walk.shown, start=1)
        ],
        companies_reporting=len(merged.answers),
        reason=None if merged.answers else "no_data",
        notes=_notes(
            _Counts(
                period=period,
                unit=unit,
                answered=merged.answered,
                wholes=merged.wholes,
                rescaled=merged.rescaled,
                positive=merged.positive,
                repeats=merged.repeats,
                not_positive=len(merged.answers) - len(candidates) + walk.not_positive,
                corrected=walk.corrected,
                lenders=walk.lenders,
                unchecked={
                    reason: sum(1 for answer in walk.shown if answer.unchecked is reason)
                    for reason in _Unchecked
                },
                filing_open=_filings_still_open(period, today=datetime.now(UTC).date()),
            )
        ),
    )


async def _frames(
    upstream: Upstream, *, concepts: list[str], unit: str, period: str
) -> dict[str, dict[int, FrameFact]]:
    try:
        async with asyncio.TaskGroup() as group:
            requests = [
                group.create_task(upstream.frame(concept, unit=unit, period=period))
                for concept in concepts
            ]
    except* UpstreamError as failures:
        raise failures.exceptions[0] from None
    return {
        concept: {fact.cik: fact for fact in frame.value.data}
        for concept, request in zip(concepts, requests, strict=True)
        if (frame := request.result()) is not None
    }


class _Merged(BaseModel):
    answers: list[_Answer]
    # By concept, how many companies it answered for.
    answered: dict[str, int]
    # Companies whose first concept held a part of a later one's figure.
    wholes: int
    # Companies whose first concept's net income was a later one's in the wrong scale.
    rescaled: int
    # Companies whose first concept's revenue was zero or negative, and a later one's positive.
    positive: int
    # Subsidiaries filing with their parent, under whose name the frames repeat its figure.
    repeats: int


def _merge(
    concepts: list[str], frames: dict[str, dict[int, FrameFact]], *, listed: Collection[int]
) -> _Merged:
    """Per company, the first concept's figure, or a later one's: whole, rescaled or positive."""
    parts = holds_parts(concepts)
    rescaled_by_proxies = len(concepts) > 1 and _RESCALED_BY_PROXIES.issuperset(concepts)
    answers: dict[int, _Answer] = {}
    wholes: set[int] = set()
    rescaled: set[int] = set()
    positive: set[int] = set()
    for concept in concepts:
        for cik, fact in frames.get(concept, {}).items():
            first = answers.get(cik)
            if first is not None and parts and is_whole_of(first.val, fact.val):
                wholes.add(cik)
            elif first is not None and rescaled_by_proxies and is_scale_slip(first.val, fact.val):
                rescaled.add(cik)
            elif first is not None and parts and first.val <= 0 < fact.val:
                positive.add(cik)
            elif first is not None:
                continue
            answers[cik] = _Answer(
                cik=cik,
                entity_name=fact.entity_name,
                concept=concept,
                start=fact.start,
                end=fact.end,
                val=fact.val,
                accession=fact.accn,
            )
    by_figure: dict[tuple[str, date, float], list[_Answer]] = {}
    for answer in answers.values():
        by_figure.setdefault((answer.entity_name.casefold(), answer.end, answer.val), []).append(
            answer
        )
    # The parent is the listed one, or the one whose filings carry its own CIK.
    kept = [
        min(same, key=lambda answer: (answer.cik not in listed, not _files_itself(answer)))
        for same in by_figure.values()
    ]
    return _Merged(
        answers=kept,
        repeats=len(answers) - len(kept),
        answered={
            concept: sum(1 for answer in kept if answer.concept == concept) for concept in concepts
        },
        wholes=len(wholes),
        rescaled=len(rescaled),
        positive=len(positive),
    )


def _files_itself(answer: _Answer) -> bool:
    return int(answer.accession.partition("-")[0]) == answer.cik


class _Walk(BaseModel):
    shown: list[_Answer]
    corrected: int
    lenders: int
    not_positive: int


async def _check_from_the_top(
    candidates: list[_Answer],
    *,
    persistence: Persistence | None,
    concepts: list[str],
    period: str,
    unit: str,
    order: Order,
    limit: int,
    positive_only: bool,
) -> _Walk:
    """The first `limit` candidates, each replaced by get_financials' figure: README, "Checked".

    A figure that changes goes back into the order, so the walk goes on down until `limit` hold.
    """
    sign = -1 if order is Order.DESC else 1
    # Sorted already, so a heap; the index breaks ties and finds the next bodies to read.
    heap = [(sign * answer.val, index, answer) for index, answer in enumerate(candidates)]
    bodies: dict[int, bytes] = {}
    read_up_to = 0
    shown: list[_Answer] = []
    corrected = lenders = not_positive = 0
    while heap and len(shown) < limit:
        _, index, answer = heapq.heappop(heap)
        if answer.checked or answer.unchecked:
            shown.append(answer)
            continue
        if persistence is None:
            shown.append(answer.model_copy(update={"unchecked": _Unchecked.NO_LOAD}))
            continue
        if (left := seconds_left()) is not None and left < _SECONDS_KEPT:
            shown.append(answer.model_copy(update={"unchecked": _Unchecked.OUT_OF_TIME}))
            continue
        if index >= read_up_to:
            read_up_to = index + limit
            batch = [candidate.cik for candidate in candidates[index:read_up_to]]
            bodies |= await persistence.company_facts.bodies(batch)
        body = bodies.pop(answer.cik, None)
        if body is None:
            shown.append(answer.model_copy(update={"unchecked": _Unchecked.NOT_LOADED}))
            continue
        check = await asyncio.to_thread(
            _check, body, answer=answer, concepts=concepts, period=period, unit=unit
        )
        if check.lender:
            lenders += 1
        elif positive_only and check.answer.val <= 0:
            not_positive += 1
        elif check.answer.checked and check.answer.val != answer.val:
            # Any change goes back into the order; only one beyond rounding gets a note.
            if not math.isclose(check.answer.val, answer.val, rel_tol=_SAME_FIGURE):
                corrected += 1
            heapq.heappush(heap, (sign * check.answer.val, index, check.answer))
        else:
            shown.append(check.answer)
    # A corrected figure goes back into the order after those already shown: rank by the final.
    shown.sort(key=lambda answer: sign * answer.val)
    return _Walk(shown=shown, corrected=corrected, lenders=lenders, not_positive=not_positive)


class _Check(BaseModel):
    answer: _Answer
    lender: bool = False


def _check(body: bytes, *, answer: _Answer, concepts: list[str], period: str, unit: str) -> _Check:
    """`answer` as get_financials gives it for the same fiscal period. Parses: a worker thread."""
    facts = parse_company_facts(body)
    match = _PERIOD.fullmatch(period)
    assert match, f"Unexpected calendar period {period}"
    if match[3]:
        # An instant is at a quarter's end, or at a year's for a company that files no 10-Qs.
        period_types = [PeriodType.QUARTERLY, PeriodType.ANNUAL]
    else:
        period_types = [PeriodType.QUARTERLY if match[2] else PeriodType.ANNUAL]
    for period_type in period_types:
        picked = period_figure(facts, concepts=concepts, period_type=period_type, end=answer.end)
        if picked is None:
            continue
        # Only a fees-only revenue makes a lender drop out; any other metric stays unchecked.
        if picked.lender and not BANK_FEES_ONLY.isdisjoint(concepts):
            return _Check(answer=answer, lender=True)
        if picked.figure is None:
            break
        if picked.figure.unit.casefold() != unit.casefold():
            return _Check(answer=answer.model_copy(update={"unchecked": _Unchecked.OTHER_UNIT}))
        return _Check(answer=_from_figure(answer, picked.figure))
    return _Check(answer=answer.model_copy(update={"unchecked": _Unchecked.NO_FIGURE}))


def _from_figure(answer: _Answer, figure: Reported) -> _Answer:
    return answer.model_copy(
        update={
            "concept": figure.concept,
            "start": figure.fact.start,
            "end": figure.fact.end,
            "val": figure.fact.val,
            "accession": figure.fact.accn,
            "derivation": figure.derivation,
            "checked": True,
        }
    )


def _ranked(rank: int, *, answer: _Answer, metric: str, listed: CompanyRef | None) -> RankedValue:
    company = listed or CompanyRef(cik=answer.cik, name=answer.entity_name, ticker=None)
    period = (
        f"{answer.start.isoformat()} to {answer.end.isoformat()}"
        if answer.start
        else f"at {answer.end.isoformat()}"
    )
    folder = answer.accession.replace("-", "")
    return RankedValue(
        title=f"{company.name} {metric}, {period}"
        + (" (derived)" if answer.derivation is not None else ""),
        rank=rank,
        company=company,
        concept=answer.concept,
        value=answer.val,
        period_start=answer.start,
        period_end=answer.end,
        accession=answer.accession,
        url=f"https://www.sec.gov/Archives/edgar/data/{answer.cik}/{folder}/"
        f"{answer.accession}-index.htm",
        checked=answer.checked,
        derived=answer.derivation is not None,
        derivation=answer.derivation,
    )


class _Counts(BaseModel):
    period: str
    unit: str
    answered: dict[str, int]
    wholes: int
    rescaled: int
    positive: int
    repeats: int
    not_positive: int
    corrected: int
    lenders: int
    unchecked: dict[_Unchecked, int]
    filing_open: bool


def _notes(counts: _Counts) -> list[str]:
    us_gaap_only = (
        "Frames hold US GAAP filers only: an IFRS filer, such as Shell or BP, is missing; "
        "get_financials gives its figures."
    )
    if not any(counts.answered.values()):
        return [
            f"No company reported it for {counts.period} in {counts.unit}. A balance-sheet "
            "figure is at an instant: ask for a period ending in `I`, such as `CY2025Q4I`; a "
            "flow is over a period, such as `CY2025` or `CY2025Q3`. find_metrics with a company "
            "shows its units.",
            us_gaap_only,
        ]
    notes = [
        f"The SEC fits each company's own period to {counts.period}: a fiscal year ending from "
        "late June of that year to late June of the next counts, so the figures mix periods "
        "ending in different months. Each value's period_start and period_end are the "
        "company's own.",
        "The frames answered by "
        + "; ".join(
            f"{concept} for {count} companies"
            for concept, count in counts.answered.items()
            if count
        )
        + ". Per company, the first of these concepts that it reported answers.",
        us_gaap_only,
    ]
    if counts.wholes:
        notes.append(
            f"For {_companies(counts.wholes)}, a later concept's revenue at least 3 times the "
            "first's answers instead: the first held a part, such as one segment's."
        )
    if counts.rescaled:
        notes.append(
            f"For {_companies(counts.rescaled)}, a later concept answers instead of a net income "
            "a thousand or a million times off, as a proxy statement tags it."
        )
    if counts.positive:
        notes.append(
            f"For {_companies(counts.positive)}, a later concept's positive revenue answers "
            "instead of the first's zero or negative one."
        )
    if counts.repeats:
        notes.append(
            "Left out as repeating another company's figure under its name, as a subsidiary "
            f"filing with its parent does: {_companies(counts.repeats)}."
        )
    if counts.not_positive:
        notes.append(
            f"Left out as their revenue is zero or negative: {_companies(counts.not_positive)}."
        )
    notes.append(
        "A frame holds the last figure filed for each period, sometimes from a proxy or "
        "registration statement and a thousand times off. So each figure shown with `checked` "
        "is the one get_financials takes from the company's 10-K, 10-Q, 20-F or 40-F; the "
        "figures further down are not checked, so a company whose frame figure is too small "
        "can be missing."
    )
    if counts.corrected:
        notes.append(
            f"For {_companies(counts.corrected)}, that figure differed from the frame's and took "
            "its place in the order."
        )
    if counts.lenders:
        notes.append(
            "Left out as banks and others whose contract revenue leaves out their interest "
            f"income, as get_financials judges them: {_companies(counts.lenders)}."
        )
    if unchecked := [
        f"{_companies(count)} {reason.value}" for reason, count in counts.unchecked.items() if count
    ]:
        notes.append(f"Shown as the frame has it, not checked: {'; '.join(unchecked)}.")
    if counts.filing_open:
        notes.append(
            f"Filings for {counts.period} are still due, so companies that have not filed yet "
            "are missing from the ranking."
        )
    return notes


def _filings_still_open(period: str, *, today: date) -> bool:
    match = _PERIOD.fullmatch(period)
    assert match, f"Unexpected calendar period {period}"
    year, quarter = int(match[1]), match[2]
    if quarter is None:
        return today <= date(year + 1, 9, 30)
    deadline_year, deadline_month = divmod(year * 12 + int(quarter) * 3 + 3, 12)
    return today < date(deadline_year, deadline_month + 1, 1)


def _companies(count: int) -> str:
    return f"{count} {'company' if count == 1 else 'companies'}"
