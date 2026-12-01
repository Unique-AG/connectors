import asyncio
from collections import Counter
from datetime import date
from datetime import datetime
from itertools import pairwise
from typing import ClassVar

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import ValidationError

from edgar_mcp.contexts.companies import CompanyNotFoundError
from edgar_mcp.contexts.companies import main_tickers
from edgar_mcp.contexts.companies import resolve_cik
from edgar_mcp.contexts.companies import succession
from edgar_mcp.contexts.companies import succession_note
from edgar_mcp.contexts.company_facts import RecentFilers
from edgar_mcp.contexts.concurrently import gather
from edgar_mcp.contexts.financials.aliases import BANK_FEES_ONLY
from edgar_mcp.contexts.financials.aliases import concepts_for
from edgar_mcp.contexts.financials.aliases import FALLBACK_CAVEATS
from edgar_mcp.contexts.financials.aliases import INTEREST_INCOME
from edgar_mcp.contexts.financials.aliases import NONINTEREST_INCOME
from edgar_mcp.contexts.financials.aliases import Statement
from edgar_mcp.contexts.financials.aliases import STATEMENT_METRICS
from edgar_mcp.contexts.financials.derived import quarterly_values
from edgar_mcp.contexts.financials.derived import ttm_values
from edgar_mcp.contexts.financials.facts_json import CompanyFactsJson
from edgar_mcp.contexts.financials.facts_json import Fact
from edgar_mcp.contexts.financials.facts_json import find_concept
from edgar_mcp.contexts.financials.facts_json import parse_company_facts
from edgar_mcp.contexts.financials.facts_json import parse_company_facts_json
from edgar_mcp.contexts.financials.facts_json import stored_json
from edgar_mcp.contexts.financials.models import FinancialsCompany
from edgar_mcp.contexts.financials.models import FinancialValue
from edgar_mcp.contexts.financials.models import GetFinancialsResult
from edgar_mcp.contexts.financials.models import Missing
from edgar_mcp.contexts.financials.models import NotFound
from edgar_mcp.contexts.financials.models import TooManyValuesError
from edgar_mcp.contexts.financials.models import UnknownMetricError
from edgar_mcp.contexts.financials.periods import fiscal_periods
from edgar_mcp.contexts.financials.periods import FiscalPeriod
from edgar_mcp.contexts.financials.periods import NOT_ADDITIVE
from edgar_mcp.contexts.financials.periods import PERIOD_DAYS
from edgar_mcp.contexts.financials.periods import PeriodType
from edgar_mcp.contexts.financials.periods import QUARTER_DAYS
from edgar_mcp.contexts.financials.periods import Reported
from edgar_mcp.contexts.financials.periods import reported_values
from edgar_mcp.contexts.financials.periods import reports_any
from edgar_mcp.persistence import Persistence
from edgar_mcp.shared import CachedResponse
from edgar_mcp.upstream import CurrentFiling
from edgar_mcp.upstream import FilingNotInFactsError
from edgar_mcp.upstream import holds_filing
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

# Keeps an answer near 80 kB, about 20k tokens: a figure and its share of the notes take about
# 500 bytes of JSON.
_MOST_VALUES = 150
_NOT_FOUND = 404


async def get_financials(
    *,
    upstream: Upstream,
    persistence: Persistence,
    recent: RecentFilers,
    companies: list[str],
    metrics: list[str] | None,
    statement: Statement | None,
    period_type: PeriodType,
    periods: int,
) -> GetFinancialsResult:
    """The latest `periods` figures of each metric, or a statement's, nightly or read live."""
    assert (metrics is None) != (statement is None), "either metrics or a statement"
    names = STATEMENT_METRICS[statement] if statement is not None else metrics or []
    if (asked := len(companies) * len(names) * periods) > _MOST_VALUES:
        raise TooManyValuesError(asked, _MOST_VALUES)
    wanted = {metric: concepts_for(metric) for metric in names}
    for metric, concepts in wanted.items():
        if concepts is None:
            raise UnknownMetricError(metric)
    resolved: list[int] = []
    not_found: list[NotFound] = []
    for company in companies:
        try:
            cik = await resolve_cik(upstream=upstream, company=company)
        except CompanyNotFoundError:
            not_found.append(NotFound(company=company, reason="company_not_found"))
            continue
        if cik not in resolved:
            resolved.append(cik)
    load = await persistence.company_facts.last_load()
    nightly = load.loaded_file_modified_at
    as_of = nightly.date() if nightly else None
    tickers = await main_tickers(upstream=upstream)
    bodies = await persistence.company_facts.bodies(resolved) if nightly else {}
    filed = {cik: filings for cik in resolved if nightly and (filings := recent.filings(cik))}
    lacking = await asyncio.to_thread(_lacking, filed, bodies=bodies) if filed else {}
    live = await _read_live(upstream=upstream, lacking=lacking)
    answers: list[_Answer] = []
    for cik in resolved:
        if nightly is None:
            answers.append(
                _Answer(
                    company=_company(cik, facts=None, ticker=tickers.get(cik), as_of=None),
                    missing=[Missing.not_loaded(cik=cik)],
                )
            )
            continue
        request = _Request(
            cik=cik,
            ticker=tickers.get(cik),
            body=bodies.get(cik),
            live=live.get(cik),
            nightly=nightly,
            metrics={metric: concepts or [] for metric, concepts in wanted.items()},
            statement=statement,
            period_type=period_type,
            periods=periods,
        )
        answers.append(await asyncio.to_thread(_company_financials, request))
    values = [value for answer in answers for value in answer.values]
    short = [answer.company for answer in answers if _short(answer, periods=periods)]
    successions = await _succession_notes(upstream=upstream, companies=short)
    return GetFinancialsResult(
        values=values,
        companies=[answer.company for answer in answers],
        missing=[missing for answer in answers for missing in answer.missing],
        not_found=not_found,
        as_of=as_of,
        notes=_general_notes(as_of=as_of, not_found=not_found, values=values)
        + [note for answer in answers for note in answer.notes]
        + successions,
    )


def _short(answer: _Answer, *, periods: int) -> bool:
    """Whether a company has fewer periods of a metric it reports than were asked for."""
    if any(missing.reason == "no_data_for_periods" for missing in answer.missing):
        return True
    counts = Counter(value.metric for value in answer.values)
    return any(count < periods for count in counts.values())


async def _succession_notes(*, upstream: Upstream, companies: list[FinancialsCompany]) -> list[str]:
    """Why a company short of periods may be a new registrant: README, "Successor issuers"."""

    async def note(company: FinancialsCompany) -> str | None:
        try:
            submissions = (await upstream.submissions(company.cik)).value
        except UpstreamError:
            return None
        found = succession(company.cik, submissions)
        return succession_note(company.name, found) if found else None

    return [note for note in await gather(note(company) for company in companies) if note]


def _company(
    cik: int, *, facts: CompanyFactsJson | None, ticker: str | None, as_of: datetime | None
) -> FinancialsCompany:
    name = facts.entity_name if facts and facts.entity_name else f"CIK {cik}"
    return FinancialsCompany(cik=cik, name=name, ticker=ticker, as_of=as_of)


def _lacking(
    filed: dict[int, list[CurrentFiling]], *, bodies: dict[int, bytes]
) -> dict[int, list[CurrentFiling]]:
    """Per company, its recent filings the nightly file has no figure from."""
    lacking: dict[int, list[CurrentFiling]] = {}
    for cik, filings in filed.items():
        body = bodies.get(cik)
        stored = stored_json(body) if body is not None else b""
        if missing := [filing for filing in filings if not holds_filing(stored, filing.accession)]:
            lacking[cik] = missing
    return lacking


class _Live(BaseModel):
    """A company's live facts, read for filings the nightly file lacks: README, "Same day"."""

    filings: list[CurrentFiling]
    # None when the SEC did not give them, or gave facts that don't fit the model.
    response: CachedResponse | None
    # The SEC answered without a figure from one of `filings`, or with no facts at all.
    without_filing: bool
    # The SEC has no company facts for it at all, not even from earlier filings.
    no_facts: bool = False


async def _read_live(
    *, upstream: Upstream, lacking: dict[int, list[CurrentFiling]]
) -> dict[int, _Live]:
    answers = await asyncio.gather(
        *(
            upstream.company_facts_live(
                cik,
                holding=[filing.accession for filing in filings if not filing.amendment],
                fetched_after=max(filing.accepted for filing in filings),
            )
            for cik, filings in lacking.items()
        ),
        return_exceptions=True,
    )
    live: dict[int, _Live] = {}
    for (cik, filings), answer in zip(lacking.items(), answers, strict=True):
        if isinstance(answer, UpstreamError):
            lacks_filing = isinstance(answer, FilingNotInFactsError)
            no_facts = not lacks_filing and answer.status == _NOT_FOUND
            live[cik] = _Live(
                filings=filings,
                response=None,
                without_filing=lacks_filing or no_facts,
                no_facts=no_facts,
            )
            continue
        if isinstance(answer, BaseException):
            raise answer
        live[cik] = _Live(filings=filings, response=answer, without_filing=False)
    return live


# In a bank-format income statement, interest income this share of contract revenue is a bank's.
_BANK_INTEREST_SHARE = 0.25
# Two quarters apart: a company that files no 10-Q for a quarter.
_TWO_QUARTERS_DAYS = range(160, 241)


class _Request(BaseModel):
    cik: int
    ticker: str | None
    # Gzipped, as loaded nightly; None for a company without facts.
    body: bytes | None
    live: _Live | None
    nightly: datetime
    metrics: dict[str, list[str]]
    statement: Statement | None
    period_type: PeriodType
    periods: int


class _Answer(BaseModel):
    company: FinancialsCompany
    values: list[FinancialValue] = []
    missing: list[Missing] = []
    notes: list[str] = []


def _company_financials(request: _Request) -> _Answer:
    live = request.live
    facts = None
    if live is not None and live.response is not None:
        facts = _parse_live(live.response.body)
        if facts is None:
            live = live.model_copy(update={"response": None})
    read_at = live.response.fetched_at if live is not None and live.response else None
    if facts is None and request.body is not None:
        facts = parse_company_facts(request.body)
    company = _company(
        request.cik, facts=facts, ticker=request.ticker, as_of=read_at or request.nightly
    )
    name = company.name
    if facts is None or not facts.facts:
        missing = (
            _not_in_company_facts(request.cik, name=name, live=live)
            if live is not None
            else Missing.no_financial_data(cik=request.cik, name=name)
        )
        return _Answer(company=company, missing=[missing])
    history = fiscal_periods(facts, period_type=request.period_type)
    targets = history[: request.periods]
    answer = _Answer(company=company)
    if live is not None:
        answer.notes += _live_notes(name, live=live, nightly=request.nightly)
    fees_only = _is_lender(facts, history=history, targets=targets, period_type=request.period_type)
    splits = _splits(facts)
    for metric, asked_concepts in request.metrics.items():
        concepts = asked_concepts
        if fees_only and len(asked_concepts) > 1:
            concepts = [concept for concept in asked_concepts if concept not in BANK_FEES_ONLY]
        reported = _figures(
            facts,
            concepts=concepts,
            period_type=request.period_type,
            history=history,
            count=request.periods,
        )
        chosen = [reported[period.end] for period in targets if period.end in reported]
        if concepts != asked_concepts and not chosen:
            answer.missing.append(
                Missing(
                    cik=request.cik,
                    metric=metric,
                    reason="metric_not_reported",
                    message=f"{name} earns interest income, which its contract revenue leaves "
                    "out: that contract revenue covers fees alone, so it has no single revenue "
                    "figure. Ask for us-gaap:InterestIncomeExpenseNet or "
                    "us-gaap:InterestAndDividendIncomeOperating, and us-gaap:NoninterestIncome.",
                )
            )
            continue
        if not reports_any(facts, concepts):
            answer.missing.append(
                Missing(
                    cik=request.cik,
                    metric=metric,
                    reason="metric_not_reported",
                    message=f"{name} reports {metric} under none of its concepts. find_metrics "
                    "with this company lists the concepts it reports.",
                )
            )
            continue
        words = _PERIOD_WORDS[request.period_type]
        # With no figure returned, as for a share count reported only in 10-Qs asked as a TTM,
        # the concepts' own units say whether it is a count.
        units = {figure.unit for figure in reported.values()} or _source_units(facts, concepts)
        counts = bool(units) and units <= NOT_ADDITIVE
        gaps = [period for period in targets if period.end not in reported]
        uncomputed = [
            period.end for period in gaps if counts and _derived_only(period, request.period_type)
        ]
        if unreported := [period.end for period in gaps if period.end not in uncomputed]:
            answer.missing.append(
                Missing(
                    cik=request.cik,
                    metric=metric,
                    reason="no_data_for_periods",
                    message=f"{name} reported no {metric} for the {words} ending "
                    f"{_dates(unreported)}.",
                )
            )
        if not targets:
            answer.missing.append(
                Missing(
                    cik=request.cik,
                    metric=metric,
                    reason="no_data_for_periods",
                    message=f"{name} reported no {metric} for the {words} it filed.",
                )
            )
        if uncomputed:
            answer.missing.append(
                Missing(
                    cik=request.cik,
                    metric=metric,
                    reason="not_derived",
                    message=f"No filing reports {name}'s {metric} for the {words} ending "
                    f"{_dates(uncomputed)}, and a share count or ratio is not derived from "
                    "other periods, as it doesn't add up. "
                    + _SHARE_COUNTS_INSTEAD[request.period_type],
                )
            )
        held = _hold_back(
            chosen, splits=splits, cik=request.cik, company=name, metric=metric, words=words
        )
        answer.missing += held.missing
        answer.values += [
            _value(figure, metric=metric, company=name, cik=request.cik) for figure in held.served
        ]
        answer.notes += _metric_notes(company=name, metric=metric, chosen=held.served)
        answer.notes += _split_notes(splits, company=name, metric=metric, chosen=held.served)
    answer.notes += _period_notes(company=name, targets=targets, period_type=request.period_type)
    if request.statement is not None and targets:
        answer.notes.append(_statement_note(name, statement=request.statement, cik=request.cik))
    return answer


def _parse_live(body: bytes) -> CompanyFactsJson | None:
    """None for a body that doesn't fit the model or holds no facts: the nightly file answers."""
    try:
        facts = parse_company_facts_json(body)
    except ValidationError:
        return None
    # Taxonomies without a concept, as in `{"facts": {"us-gaap": {}}}`, hold no facts either.
    return facts if any(facts.facts.values()) else None


def _live_notes(name: str, *, live: _Live, nightly: datetime) -> list[str]:
    filed = _filed(live.filings)
    if live.response is not None:
        body = live.response.body
        return [
            f"{name} filed {filed} that the nightly file lacks: its figures were read live from "
            f"the SEC at {live.response.fetched_at.isoformat()}."
        ] + [
            f"The SEC's live figures hold nothing from {name}'s {filing.form} at "
            f"{filing.accepted.isoformat()}: an amendment that changes no figures adds none."
            for filing in live.filings
            if not holds_filing(body, filing.accession)
        ]
    if live.without_filing:
        return [
            f"{name} filed {filed} that the SEC's company facts don't include, in the nightly "
            f"file or live: its figures are as of the nightly file of {nightly.date().isoformat()}."
        ]
    return [
        f"{name} filed {filed} that the nightly file lacks, and the SEC's live figures couldn't be "
        f"read: its figures are as of the nightly file of {nightly.date().isoformat()}."
    ]


def _not_in_company_facts(cik: int, *, name: str, live: _Live) -> Missing:
    filed = _filed(live.filings)
    if live.response is not None or live.no_facts:
        message = (
            f"{name} filed {filed}, and the SEC's company facts hold none of its figures, from "
            "that filing or before. get_filing reads the filing itself."
        )
    elif live.without_filing:
        message = (
            f"{name} filed {filed}, which the SEC's company facts don't include yet, and the "
            "nightly file has none of its figures. Try again later, or get_filing reads the "
            "filing itself."
        )
    else:
        message = (
            f"{name} filed {filed}, the nightly file has none of its figures, and the SEC's live "
            "figures couldn't be read. Try again shortly, or get_filing reads the filing itself."
        )
    return Missing(cik=cik, metric=None, reason="not_in_company_facts", message=message)


def _filed(filings: list[CurrentFiling]) -> str:
    """The filings, oldest first: `a 10-Q at 2026-11-30T06:15:58-05:00 and a 10-Q/A at …`."""
    return " and ".join(
        f"a {filing.form} at {filing.accepted.isoformat()}" for filing in reversed(filings)
    )


class PeriodFigure(BaseModel):
    """get_financials' figure for one fiscal period of a company, or why it has none."""

    figure: Reported | None
    # Contract revenue covers its fees alone, so `revenue` has no figure: README, "Aliases".
    lender: bool


def period_figure(
    facts: CompanyFactsJson, *, concepts: list[str], period_type: PeriodType, end: date
) -> PeriodFigure | None:
    """The figure get_financials gives for the fiscal period ending `end`, if one ends then."""
    history = fiscal_periods(facts, period_type=period_type)
    index = next((index for index, period in enumerate(history) if period.end == end), None)
    if index is None:
        return None
    targets = history[index : index + 1]
    lender = _is_lender(facts, history=history, targets=targets, period_type=period_type)
    if lender and len(concepts) > 1:
        concepts = [concept for concept in concepts if concept not in BANK_FEES_ONLY]
    reported = _figures(
        facts, concepts=concepts, period_type=period_type, history=history, count=index + 1
    )
    figure = reported.get(end)
    if figure is not None and _disagreeing([figure], splits=_splits(facts)).held:
        return PeriodFigure(figure=None, lender=False)
    return PeriodFigure(figure=figure, lender=lender and figure is None)


_PERIOD_WORDS = {
    PeriodType.ANNUAL: "fiscal years",
    PeriodType.QUARTERLY: "fiscal quarters",
    PeriodType.TTM: "trailing twelve months",
}
_SHARE_COUNTS_INSTEAD = {
    PeriodType.ANNUAL: "",
    PeriodType.QUARTERLY: "`annual` gives the fiscal year's.",
    PeriodType.TTM: "`annual` gives each fiscal year's, and `quarterly` each 10-Q quarter's.",
}


def _source_units(facts: CompanyFactsJson, concepts: list[str]) -> set[str]:
    return {
        unit
        for name in concepts
        if (concept := find_concept(facts, name)) is not None
        for unit in concept.units
    }


def _derived_only(period: FiscalPeriod, period_type: PeriodType) -> bool:
    """Whether only a derived figure answers it: a fourth quarter, or a TTM short of a year end."""
    match period_type:
        case PeriodType.ANNUAL:
            return False
        case PeriodType.QUARTERLY:
            return period.fourth_quarter
        case PeriodType.TTM:
            return not period.fourth_quarter


def _hold_back(
    chosen: list[Reported],
    *,
    splits: list[_Split],
    cik: int,
    company: str,
    metric: str,
    words: str,
) -> _HeldBack:
    """The derived figures whose parts disagree, as `missing`, and the rest: README, "Derived"."""
    disagreeing = _disagreeing(chosen, splits=splits)
    restated, across = disagreeing.restated, disagreeing.across
    missing: list[Missing] = []
    if restated:
        missing.append(
            Missing(
                cik=cik,
                metric=metric,
                reason="not_derived",
                message=f"{company} {metric} for the {words} ending "
                f"{_dates([figure.fact.end for figure in restated])} is left out: a later filing "
                "restated one of the figures it is computed from and not the other, as after a "
                "sale of a business or a stock split, so they cover different things. `annual` "
                "gives each fiscal year as last reported.",
            )
        )
    for split, figures in across.items():
        missing.append(
            Missing(
                cik=cik,
                metric=metric,
                reason="not_derived",
                message=f"{company} {metric} for the {words} ending "
                f"{_dates([figure.fact.end for figure in figures])} is left out: "
                f"{_split_words(split)}, between the filings of the figures it is computed from, "
                "so they may count shares on different bases. `annual` gives each fiscal year as "
                "last reported.",
            )
        )
    held = {id(figure) for figure in disagreeing.held}
    return _HeldBack(
        served=[figure for figure in chosen if id(figure) not in held], missing=missing
    )


class _HeldBack(BaseModel):
    served: list[Reported]
    missing: list[Missing]


class _Disagreeing(BaseModel):
    """Derived figures whose parts disagree: one restated after the other, or across a split."""

    restated: list[Reported]
    across: dict[_Split, list[Reported]]

    @property
    def held(self) -> list[Reported]:
        return [*self.restated, *(figure for figures in self.across.values() for figure in figures)]


def _disagreeing(chosen: list[Reported], *, splits: list[_Split]) -> _Disagreeing:
    restated = [figure for figure in chosen if figure.restated]
    across: dict[_Split, list[Reported]] = {}
    for figure in chosen:
        if figure.restated or "/shares" not in figure.unit or not figure.parts:
            continue
        filed = [part.filed for part in figure.parts]
        if split := next((s for s in splits if s.between(min(filed), max(filed))), None):
            across.setdefault(split, []).append(figure)
    return _Disagreeing(restated=restated, across=across)


def _figures(
    facts: CompanyFactsJson,
    *,
    concepts: list[str],
    period_type: PeriodType,
    history: list[FiscalPeriod],
    count: int,
) -> dict[date, Reported]:
    match period_type:
        case PeriodType.ANNUAL:
            return reported_values(
                facts, concepts=concepts, period_type=period_type, periods=history
            )
        case PeriodType.QUARTERLY:
            return quarterly_values(facts, concepts=concepts, periods=history, count=count)
        case PeriodType.TTM:
            return ttm_values(facts, concepts=concepts, quarters=history, count=count)


def _value(figure: Reported, *, metric: str, company: str, cik: int) -> FinancialValue:
    fact = figure.fact
    return FinancialValue(
        title=f"{company} {metric}, {_period_words(fact.start, fact.end)}"
        + (" (derived)" if figure.derivation is not None else ""),
        cik=cik,
        metric=metric,
        concept=figure.concept,
        label=figure.label,
        unit=figure.unit,
        period_start=fact.start,
        period_end=fact.end,
        value=fact.val,
        form=fact.form,
        filed=fact.filed,
        accession=fact.accn,
        url=_filing_url(cik, fact.accn),
        derived=figure.derivation is not None,
        derivation=figure.derivation,
    )


def _is_lender(
    facts: CompanyFactsJson,
    *,
    history: list[FiscalPeriod],
    targets: list[FiscalPeriod],
    period_type: PeriodType,
) -> bool:
    """Whether contract revenue leaves out interest income in a period `targets` cover."""
    if period_type is PeriodType.ANNUAL:
        return _contract_revenue_is_fees(
            facts, history=history, asked=targets, period_type=period_type
        )
    # A trailing twelve months sums the quarter it ends at and the three before.
    quarters = history[: len(targets) + 3] if period_type is PeriodType.TTM else targets
    years = fiscal_periods(facts, period_type=PeriodType.ANNUAL)
    covering = [
        year
        for year in years
        if any(0 <= (year.end - quarter.end).days < _YEAR_STARTS for quarter in quarters)
    ]
    return _contract_revenue_is_fees(
        facts, history=history, asked=quarters, period_type=PeriodType.QUARTERLY
    ) or _contract_revenue_is_fees(
        facts, history=years, asked=covering, period_type=PeriodType.ANNUAL
    )


# A quarter ending less than this before a fiscal year's end falls in that year.
_YEAR_STARTS = PERIOD_DAYS[PeriodType.ANNUAL].start


def _contract_revenue_is_fees(
    facts: CompanyFactsJson,
    *,
    history: list[FiscalPeriod],
    asked: list[FiscalPeriod],
    period_type: PeriodType,
) -> bool:
    """Whether contract revenue leaves out a lender's interest income in one of `asked`."""
    ends = {period.end for period in asked}

    def by_end(concepts: list[str]) -> dict[date, Reported]:
        values = reported_values(facts, concepts=concepts, period_type=period_type, periods=history)
        return {end: figure for end, figure in values.items() if end in ends}

    contract = by_end(sorted(BANK_FEES_ONLY))
    noninterest = by_end([NONINTEREST_INCOME])
    interest_by_concept = [by_end([concept]) for concept in INTEREST_INCOME]
    for end, fees in contract.items():
        interest = max(
            (
                values[end].fact.val
                for values in interest_by_concept
                if end in values and values[end].unit == fees.unit
            ),
            default=None,
        )
        if interest is None or interest <= 0:
            continue
        share = _BANK_INTEREST_SHARE if end in noninterest else 1
        if interest >= share * fees.fact.val:
            return True
    return False


def _period_notes(
    *, company: str, targets: list[FiscalPeriod], period_type: PeriodType
) -> list[str]:
    """Notes on fiscal periods that are not one apart: a changed fiscal year or a skipped period."""
    usual = (
        [PERIOD_DAYS[PeriodType.ANNUAL]]
        if period_type is PeriodType.ANNUAL
        else [QUARTER_DAYS, _TWO_QUARTERS_DAYS]
    )
    odd = [
        (later.end, earlier.end)
        for later, earlier in pairwise(targets)
        if not any((later.end - earlier.end).days in days for days in usual)
    ]
    return [
        f"{company}'s periods ending {earlier.isoformat()} and {later.isoformat()} are not one "
        f"{'year' if period_type is PeriodType.ANNUAL else 'quarter'} apart: it may have "
        "changed its fiscal year."
        for later, earlier in odd
    ]


def _metric_notes(*, company: str, metric: str, chosen: list[Reported]) -> list[str]:
    """Notes on the concepts, units and later filings behind `chosen`."""
    notes: list[str] = []
    for concept in dict.fromkeys(figure.concept for figure in chosen):
        if caveat := FALLBACK_CAVEATS.get(concept):
            notes.append(f"{company} {metric} is {concept}, which {caveat}.")
    by_concept: dict[str, list[date]] = {}
    for figure in chosen:
        by_concept.setdefault(figure.concept, []).append(figure.fact.end)
    if len(by_concept) > 1:
        parts = [
            f"{concept} for the periods ending {_dates(ends)}"
            for concept, ends in by_concept.items()
        ]
        notes.append(f"{company} {metric} is answered by {'; '.join(parts)}.")
    by_unit: dict[str, list[date]] = {}
    for figure in chosen:
        by_unit.setdefault(figure.unit, []).append(figure.fact.end)
    if len(by_unit) > 1:
        parts = [f"{unit} for the periods ending {_dates(ends)}" for unit, ends in by_unit.items()]
        notes.append(f"{company} {metric} is in {'; '.join(parts)}: convert before comparing them.")
    if repeated := [figure.fact.end for figure in chosen if figure.reporters > 1]:
        notes.append(
            f"{company} {metric} for the periods ending {_dates(repeated)} is as last reported, "
            "in a later filing that repeats it; each figure links to the filing it comes from."
        )
    return notes


_SHARES_OUTSTANDING = "dei:EntityCommonStockSharesOutstanding"
# Shares outstanding that grow or shrink by at least this factor between two cover pages may be
# a split, a reverse split or a share issuance. Above the ceiling, a cover page misstated its unit.
_SPLIT_FACTORS = (1.8, 100)


class _Cover(BaseModel):
    """Shares outstanding as a cover page gives them."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    day: date
    shares: float
    # When the filing that carries it was filed, a few days after `day`.
    filed: date


class _Split(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    before: _Cover
    after: _Cover

    def between(self, first: date, last: date) -> bool:
        """Whether it may fall between filings made on `first` and on `last`."""
        return first < self.after.filed and self.before.filed < last


def _split_words(split: _Split) -> str:
    return (
        f"its shares outstanding went from {split.before.shares:,.0f} on "
        f"{split.before.day.isoformat()} to {split.after.shares:,.0f} on "
        f"{split.after.day.isoformat()}, {split.after.shares / split.before.shares:.3g} times as "
        "many: a stock split, reverse split or large share issuance"
    )


def _split_notes(
    splits: list[_Split], *, company: str, metric: str, chosen: list[Reported]
) -> list[str]:
    """A jump in shares outstanding near the filings of share figures, which a split restates."""
    if not any("shares" in figure.unit for figure in chosen):
        return []
    filed = [part.filed for figure in chosen for part in figure.parts or [figure.fact]]
    return [
        f"{company} {metric}: {_split_words(split)}. If it was a split, those of these figures "
        "filed before it are not adjusted for it."
        for split in splits
        if split.between(min(filed), max(filed))
    ]


def _splits(facts: CompanyFactsJson) -> list[_Split]:
    """Each jump in shares outstanding between two cover pages: README, "Stock splits"."""
    concept = find_concept(facts, _SHARES_OUTSTANDING)
    rows: list[Fact] = [fact for rows in concept.units.values() for fact in rows] if concept else []
    # A cover date's count as last filed, which corrects it, and when it was first filed.
    by_day: dict[date, _Cover] = {}
    for fact in sorted(rows, key=lambda fact: (fact.filed, fact.accn)):
        if fact.val > 0:
            first = by_day.get(fact.end)
            filed = first.filed if first else fact.filed
            by_day[fact.end] = _Cover(day=fact.end, shares=fact.val, filed=filed)
    covers = sorted(by_day.values(), key=lambda cover: cover.day)
    low, high = _SPLIT_FACTORS
    return [
        _Split(before=before, after=after)
        for before, after in pairwise(covers)
        if low <= max(after.shares / before.shares, before.shares / after.shares) <= high
    ]


_STATEMENT_NAMES = {
    Statement.INCOME: "income statement",
    Statement.BALANCE_SHEET: "balance sheet",
    Statement.CASH_FLOW: "cash flow statement",
}


def _statement_note(company: str, *, statement: Statement, cik: int) -> str:
    return (
        f"{company}'s {_STATEMENT_NAMES[statement]} is approximated by a fixed list of metrics: "
        "company facts don't say which figures a company puts on which statement, so a line may "
        "be missing or differ from the one presented. The filings linked from each figure show "
        f"the statement as presented; list_filings for CIK {cik} finds them."
    )


def _dates(ends: list[date]) -> str:
    return ", ".join(end.isoformat() for end in sorted(ends))


def _general_notes(
    *, as_of: date | None, not_found: list[NotFound], values: list[FinancialValue]
) -> list[str]:
    notes: list[str] = []
    if any(value.derived for value in values):
        notes.append(
            "A figure marked `derived` was computed here from reported ones, as its "
            "`derivation` says, because no filing reports it as such."
        )
    if as_of is None:
        notes.append(
            "The SEC's company facts have not been loaded yet; the figures are empty until the "
            "first load finishes."
        )
    else:
        notes.append(
            f"Figures are as of the SEC's companyfacts file of {as_of.isoformat()} or later, or "
            "read live, as each company's `as_of` says: a load in progress may already have "
            "newer figures for some companies."
        )
    for missing in not_found:
        notes.append(
            f"{missing.company} isn't a ticker or CIK in EDGAR. Use find_company to look it up."
        )
    return notes


def _period_words(start: date | None, end: date) -> str:
    if start is None:
        return f"at {end.isoformat()}"
    return f"{start.isoformat()} to {end.isoformat()}"


def _filing_url(cik: int, accession: str) -> str:
    folder = accession.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{accession}-index.htm"
