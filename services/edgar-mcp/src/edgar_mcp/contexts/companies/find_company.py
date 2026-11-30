from enum import IntEnum
from enum import StrEnum
import re

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies.models import CompanyRef
from edgar_mcp.contexts.companies.resolve_company import fund_with_ticker
from edgar_mcp.contexts.companies.resolve_company import normalize_ticker
from edgar_mcp.upstream import CompanyTicker
from edgar_mcp.upstream import EntityHit
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

_MAX_MATCHES = 10
_PUNCTUATION = re.compile(r"[^0-9a-z]+")


async def find_company(*, upstream: Upstream, query: str) -> FindCompanyResult:
    """Companies, funds and filers without a ticker that match `query`, best first."""
    ranked = _rank_companies((await upstream.company_tickers()).value, query=query)
    if not ranked or ranked[0][0] is not _Rank.TICKER:
        fund = await _fund_match(upstream=upstream, ticker=normalize_ticker(query))
        if fund is not None:
            ranked.insert(0, (_Rank.TICKER, fund))
    matches = [match for _, match in ranked]
    notes: list[str] = []
    listed_too_many = len(matches) > _MAX_MATCHES
    lookup_failed = False
    if not listed_too_many and (not ranked or ranked[0][0] > _Rank.CIK):
        listed = {match.company.cik for match in matches}
        try:
            looked_up = (await upstream.entity_search(query)).value.hits
        except UpstreamError:
            lookup_failed = True
            notes.append(
                "The SEC's name lookup is unavailable, so only filers with a listed ticker were "
                "searched. Try again shortly."
            )
        else:
            matches += [_filer(hit) for hit in looked_up.hits if hit.cik not in listed]
            if looked_up.total.value > len(looked_up.hits):
                notes.append(
                    f"The SEC's name lookup found {looked_up.total.value} filers and gives the "
                    f"best {len(looked_up.hits)}. Add more of the name to narrow it."
                )
    if len(matches) > _MAX_MATCHES:
        notes.append(f"{len(matches)} filers matched; the best {_MAX_MATCHES} are listed.")
    if listed_too_many:
        notes.append(
            "Filers without a listed ticker were not searched: add more of the name to include "
            "them."
        )
    if not matches and not lookup_failed:
        notes.append("Nothing matched. Try another spelling, the full name, the ticker or the CIK.")
    return FindCompanyResult(companies=matches[:_MAX_MATCHES], notes=notes)


def _filer(hit: EntityHit) -> CompanyMatch:
    tickers = hit.source.tickers
    name = hit.source.entity
    if tickers:
        name = name.removesuffix(f"({tickers})").strip()
    return CompanyMatch(
        company=CompanyRef(
            cik=hit.cik,
            name=name,
            ticker=normalize_ticker(tickers.split(",")[0]) if tickers else None,
        ),
        kind=FilerKind.COMPANY if tickers else FilerKind.FILER,
    )


def _rank_companies(
    companies: list[CompanyTicker], *, query: str
) -> list[tuple[_Rank, CompanyMatch]]:
    """Each matching company once, at its best rank, then in the SEC's order (largest first)."""
    ticker = normalize_ticker(query)
    name = _plain(query)
    cik = int(query) if query.strip().isdigit() else None
    main_ticker: dict[int, str] = {}
    for entry in companies:
        main_ticker.setdefault(entry.cik, entry.ticker)
    best: dict[int, tuple[_Rank, CompanyMatch]] = {}
    for entry in companies:
        rank = _rank(entry, ticker=ticker, name=name, cik=cik)
        if rank is None or (entry.cik in best and best[entry.cik][0] <= rank):
            continue
        shown_ticker = entry.ticker if rank is _Rank.TICKER else main_ticker[entry.cik]
        company = CompanyRef(cik=entry.cik, name=entry.title, ticker=shown_ticker)
        best[entry.cik] = (rank, CompanyMatch(company=company, kind=FilerKind.COMPANY))
    return sorted(best.values(), key=lambda ranked: ranked[0])


def _rank(entry: CompanyTicker, *, ticker: str, name: str, cik: int | None) -> _Rank | None:
    title = _plain(entry.title)
    if entry.ticker == ticker:
        return _Rank.TICKER
    if entry.cik == cik:
        return _Rank.CIK
    if name and title.startswith(name):
        return _Rank.NAME_START
    if name and name in title:
        return _Rank.NAME_CONTAINS
    return None


async def _fund_match(*, upstream: Upstream, ticker: str) -> CompanyMatch | None:
    fund = await fund_with_ticker(upstream=upstream, ticker=ticker)
    if fund is None:
        return None
    trust = (await upstream.submissions(fund.cik)).value
    return CompanyMatch(
        company=CompanyRef(cik=fund.cik, name=trust.name, ticker=fund.symbol.upper()),
        kind=FilerKind.FUND,
        series_id=fund.series_id,
        share_class=fund.class_id,
    )


def _plain(text: str) -> str:
    return _PUNCTUATION.sub(" ", text.lower()).strip()


class _Rank(IntEnum):
    TICKER = 0
    CIK = 1
    NAME_START = 2
    NAME_CONTAINS = 3


class FilerKind(StrEnum):
    COMPANY = "company"
    FUND = "fund"
    FILER = "filer"


class CompanyMatch(BaseModel):
    company: CompanyRef = Field(
        description="The filer. Its `ticker` or `cik` is what the other tools take."
    )
    kind: FilerKind = Field(
        description="`company` for a listed company, `fund` for a mutual fund or ETF share "
        "class, whose `company` is the trust that files for it, `filer` for any other filer "
        "without a listed ticker, such as an investment manager, a private company or a person."
    )
    series_id: str | None = Field(
        default=None, description="For a fund, the SEC's id of the fund, e.g. `S000002848`."
    )
    share_class: str | None = Field(
        default=None, description="For a fund, the SEC's id of the share class, e.g. `C000007806`."
    )


class FindCompanyResult(BaseModel):
    companies: list[CompanyMatch] = Field(description="Up to 10 matches, best first.")
    notes: list[str] = Field(description="How to read the result, e.g. that it was cut short.")
