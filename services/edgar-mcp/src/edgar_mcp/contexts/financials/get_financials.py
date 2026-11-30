import asyncio
from datetime import date

from pydantic import BaseModel

from edgar_mcp.contexts.companies import CompanyNotFoundError
from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import main_tickers
from edgar_mcp.contexts.companies import resolve_cik
from edgar_mcp.contexts.financials.aliases import concepts_for
from edgar_mcp.contexts.financials.facts_json import parse_company_facts
from edgar_mcp.contexts.financials.models import CompanyFinancials
from edgar_mcp.contexts.financials.models import FinancialValue
from edgar_mcp.contexts.financials.models import GetFinancialsResult
from edgar_mcp.contexts.financials.models import Missing
from edgar_mcp.contexts.financials.models import NotFound
from edgar_mcp.contexts.financials.models import UnknownMetricError
from edgar_mcp.contexts.financials.periods import fiscal_periods
from edgar_mcp.contexts.financials.periods import PeriodType
from edgar_mcp.contexts.financials.periods import Reported
from edgar_mcp.contexts.financials.periods import reported_values
from edgar_mcp.contexts.financials.periods import reports_any
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import Upstream


async def get_financials(
    *,
    upstream: Upstream,
    persistence: Persistence,
    companies: list[str],
    metrics: list[str],
    period_type: PeriodType,
    periods: int,
) -> GetFinancialsResult:
    """The `periods` most recent annual or quarterly figures of each metric for each company,
    from the company facts loaded nightly: no SEC request but the daily ticker file. A metric is
    an alias, resolved per period, or an XBRL concept.
    """
    wanted = {metric: concepts_for(metric) for metric in metrics}
    for metric, concepts in wanted.items():
        if concepts is None:
            raise UnknownMetricError(metric)
    resolved: dict[int, str] = {}
    not_found: list[NotFound] = []
    for company in companies:
        try:
            resolved.setdefault(await resolve_cik(upstream=upstream, company=company), company)
        except CompanyNotFoundError:
            not_found.append(NotFound(company=company, reason="company_not_found"))
    bodies = await persistence.company_facts.bodies(list(resolved))
    tickers = await main_tickers(upstream=upstream)
    results: list[CompanyFinancials] = []
    notes: list[str] = []
    for cik, asked in resolved.items():
        if cik not in bodies and cik not in tickers:
            not_found.append(NotFound(company=asked, reason="company_not_found"))
            continue
        answer = await asyncio.to_thread(
            _company_financials,
            _Request(
                cik=cik,
                ticker=tickers.get(cik),
                body=bodies.get(cik),
                metrics={metric: concepts or [] for metric, concepts in wanted.items()},
                period_type=period_type,
                periods=periods,
            ),
        )
        results.append(answer.financials)
        notes += answer.notes
    load = await persistence.company_facts.last_load()
    as_of = load.loaded_file_modified_at.date() if load.loaded_file_modified_at else None
    return GetFinancialsResult(
        results=results,
        not_found=not_found,
        as_of=as_of,
        notes=_general_notes(as_of=as_of, not_found=not_found) + notes,
    )


class _Request(BaseModel):
    cik: int
    ticker: str | None
    body: bytes | None
    metrics: dict[str, list[str]]
    period_type: PeriodType
    periods: int


class _Answer(BaseModel):
    financials: CompanyFinancials
    notes: list[str]


def _company_financials(request: _Request) -> _Answer:
    facts = parse_company_facts(request.body) if request.body is not None else None
    name = facts.entity_name if facts and facts.entity_name else f"CIK {request.cik}"
    company = CompanyRef(cik=request.cik, name=name, ticker=request.ticker)
    if facts is None or not facts.facts:
        no_data = Missing(
            metric=None,
            reason="no_financial_data",
            message=f"{name} files no XBRL financial data with the SEC, as many funds, shells "
            "and foreign issuers do. list_filings shows what it files.",
        )
        return _Answer(
            financials=CompanyFinancials(company=company, values=[], missing=[no_data]), notes=[]
        )
    targets = fiscal_periods(facts, period_type=request.period_type)[: request.periods]
    values: list[FinancialValue] = []
    missing: list[Missing] = []
    notes: list[str] = []
    for metric, concepts in request.metrics.items():
        reported = reported_values(
            facts, concepts=concepts, period_type=request.period_type, periods=targets
        )
        if not reports_any(facts, concepts):
            missing.append(
                Missing(
                    metric=metric,
                    reason="metric_not_reported",
                    message=f"{name} reports {metric} under none of its concepts. find_metrics "
                    "with this company lists the concepts it reports.",
                )
            )
            continue
        gaps = [period.end for period in targets if period.end not in reported]
        if gaps or not targets:
            missing.append(
                Missing(
                    metric=metric,
                    reason="no_data_for_periods",
                    message=f"{name} reported no {metric} for the {request.period_type.value} "
                    + (f"periods ending {_dates(gaps)}." if gaps else "periods it filed."),
                )
            )
        chosen = [reported[period.end] for period in targets if period.end in reported]
        values += [
            _value(figure, metric=metric, company=name, cik=request.cik) for figure in chosen
        ]
        notes += _metric_notes(company=name, metric=metric, chosen=chosen)
    return _Answer(
        financials=CompanyFinancials(company=company, values=values, missing=missing), notes=notes
    )


def _value(figure: Reported, *, metric: str, company: str, cik: int) -> FinancialValue:
    fact = figure.fact
    return FinancialValue(
        title=f"{company} {metric}, {_period_words(fact.start, fact.end)}",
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
        derived=False,
        derivation=None,
    )


def _metric_notes(*, company: str, metric: str, chosen: list[Reported]) -> list[str]:
    """Which concept answered which periods, when it was more than one, and which figures come
    from a later filing than their period's own.
    """
    notes: list[str] = []
    by_concept: dict[str, list[date]] = {}
    for figure in chosen:
        by_concept.setdefault(figure.concept, []).append(figure.fact.end)
    if len(by_concept) > 1:
        parts = [
            f"{concept} for the periods ending {_dates(ends)}"
            for concept, ends in by_concept.items()
        ]
        notes.append(f"{company} {metric} is answered by {'; '.join(parts)}.")
    repeated: dict[str, list[Reported]] = {}
    for figure in chosen:
        if figure.reporters > 1:
            repeated.setdefault(figure.fact.accn, []).append(figure)
    for figures in repeated.values():
        fact = figures[0].fact
        notes.append(
            f"{company} {metric} for the periods ending {_dates([f.fact.end for f in figures])} "
            f"is as last reported, in the {fact.form} filed {fact.filed.isoformat()}, which "
            "repeats it; its link is to that filing."
        )
    return notes


def _dates(ends: list[date]) -> str:
    return ", ".join(end.isoformat() for end in sorted(ends))


def _general_notes(*, as_of: date | None, not_found: list[NotFound]) -> list[str]:
    notes: list[str] = []
    if as_of is None:
        notes.append(
            "The SEC's company facts have not been loaded yet; the figures are empty until the "
            "first load finishes."
        )
    else:
        notes.append(f"Figures are as of the SEC's companyfacts file of {as_of.isoformat()}.")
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
