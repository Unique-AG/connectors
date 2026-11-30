import asyncio
from datetime import date

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyNotFoundError
from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import main_tickers
from edgar_mcp.contexts.companies import resolve_cik
from edgar_mcp.contexts.financials.aliases import METRIC_ALIASES
from edgar_mcp.contexts.financials.facts_json import CompanyFactsJson
from edgar_mcp.contexts.financials.facts_json import parse_company_facts
from edgar_mcp.contexts.financials.models import Missing
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import Upstream


async def find_metrics(
    *,
    upstream: Upstream,
    persistence: Persistence,
    company: str | None,
    query: str | None,
    limit: int,
) -> FindMetricsResult:
    """Aliases and, for a company, the concepts it reports, newest first, that match every word."""
    words = query.lower().split() if query else []
    aliases = [
        MetricAlias(alias=alias, concepts=concepts)
        for alias, concepts in METRIC_ALIASES.items()
        if _matches(words, alias, *concepts)
    ]
    if company is None:
        return FindMetricsResult(aliases=aliases, company=None, reported=[], reason=None, notes=[])
    try:
        cik = await resolve_cik(upstream=upstream, company=company)
    except CompanyNotFoundError:
        return FindMetricsResult(
            aliases=aliases,
            company=None,
            reported=[],
            reason="company_not_found",
            notes=[f"{company} isn't a ticker or CIK in EDGAR. Use find_company to look it up."],
        )
    if (await persistence.company_facts.last_load()).loaded_file_modified_at is None:
        return FindMetricsResult(
            aliases=aliases,
            company=None,
            reported=[],
            reason="not_loaded",
            notes=[Missing.not_loaded(cik=cik).message],
        )
    body = (await persistence.company_facts.bodies([cik])).get(cik)
    ticker = (await main_tickers(upstream=upstream)).get(cik)
    facts = await asyncio.to_thread(parse_company_facts, body) if body is not None else None
    name = facts.entity_name if facts and facts.entity_name else f"CIK {cik}"
    ref = CompanyRef(cik=cik, name=name, ticker=ticker)
    if facts is None or not facts.facts:
        return FindMetricsResult(
            aliases=aliases,
            company=ref,
            reported=[],
            reason="no_financial_data",
            notes=[Missing.no_financial_data(cik=cik, name=name).message],
        )
    reported = [
        concept for concept in _reported(facts) if _matches(words, concept.concept, concept.label)
    ]
    notes: list[str] = []
    if len(reported) > limit:
        notes.append(
            f"{len(reported)} concepts match; the {limit} most recently reported are listed."
        )
    return FindMetricsResult(
        aliases=aliases, company=ref, reported=reported[:limit], reason=None, notes=notes
    )


def _reported(facts: CompanyFactsJson) -> list[ReportedConcept]:
    using: dict[str, list[str]] = {}
    for alias, concepts in METRIC_ALIASES.items():
        for concept in concepts:
            using.setdefault(concept, []).append(alias)
    reported: list[ReportedConcept] = []
    for taxonomy, concepts in facts.facts.items():
        for name, concept in concepts.items():
            ends = [fact.end for rows in concept.units.values() for fact in rows]
            if not ends:
                continue
            full_name = f"{taxonomy}:{name}"
            reported.append(
                ReportedConcept(
                    concept=full_name,
                    label=concept.label or name,
                    units=sorted(concept.units),
                    first_period_end=min(ends),
                    last_period_end=max(ends),
                    aliases=using.get(full_name, []),
                )
            )
    return sorted(
        reported, key=lambda concept: (concept.last_period_end, concept.concept), reverse=True
    )


def _matches(words: list[str], *texts: str) -> bool:
    haystack = " ".join(texts).lower()
    return all(word in haystack for word in words)


class MetricAlias(BaseModel):
    alias: str = Field(description="The name get_financials takes, e.g. `revenue`.")
    concepts: list[str] = Field(
        description="The XBRL concepts that can answer it, most exact first. The first that "
        "answers the company's latest period, unless it is a stray fact, answers every period it "
        "has; the others fill only the periods it lacks."
    )


class ReportedConcept(BaseModel):
    concept: str = Field(
        description="The XBRL concept, e.g. `us-gaap:ResearchAndDevelopmentExpense`, which "
        "get_financials takes as a metric."
    )
    label: str = Field(description="The SEC's label for it.")
    units: list[str] = Field(description="The units it is reported in, e.g. `USD`.")
    first_period_end: date = Field(description="The end of the earliest period it covers.")
    last_period_end: date = Field(description="The end of the latest period it covers.")
    aliases: list[str] = Field(description="The aliases that use it, e.g. `r_and_d`.")


class FindMetricsResult(BaseModel):
    aliases: list[MetricAlias] = Field(description="The aliases matching `query`, or all.")
    company: CompanyRef | None = Field(description="The company, when one was asked for.")
    reported: list[ReportedConcept] = Field(
        description="The concepts the company reports matching `query`, most recent first."
    )
    reason: str | None = Field(
        description="`company_not_found`, `not_loaded` (the nightly company facts are not "
        "loaded yet) or `no_financial_data` when the company's concepts can't be listed; "
        "otherwise null."
    )
    notes: list[str] = Field(description="How to read the result.")
