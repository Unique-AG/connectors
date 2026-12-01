import re

from edgar_mcp.contexts.companies.models import CompanyNotFoundError
from edgar_mcp.contexts.companies.models import CompanyRef
from edgar_mcp.upstream import FundTicker
from edgar_mcp.upstream import Upstream

_CIK = re.compile(r"(?:CIK)?0*(\d{1,10})", re.IGNORECASE)
# Every symbol in the SEC's fund file is 2 to 7 letters or digits. A longer query is a name.
_FUND_SYMBOL = re.compile(r"[A-Z0-9]{2,7}")


async def resolve_cik(*, upstream: Upstream, company: str) -> int:
    """The CIK of `company`, a company or fund ticker or a CIK, which is taken as it is."""
    text = company.strip()
    if match := _CIK.fullmatch(text):
        return int(match.group(1))
    ticker = normalize_ticker(text)
    for entry in (await upstream.company_tickers()).value:
        if entry.ticker == ticker:
            return entry.cik
    if fund := await fund_with_ticker(upstream=upstream, ticker=ticker):
        return fund.cik
    raise CompanyNotFoundError(company)


async def fund_with_ticker(*, upstream: Upstream, ticker: str) -> FundTicker | None:
    """The fund share class whose symbol is `ticker`, already normalized."""
    if not _FUND_SYMBOL.fullmatch(ticker):
        return None
    funds = (await upstream.fund_tickers()).value
    # The file writes a few symbols in lower case.
    return next((fund for fund in funds if fund.symbol.upper() == ticker), None)


async def main_tickers(*, upstream: Upstream) -> dict[int, str]:
    """Each listed company's first ticker in the SEC's file, which lists its main class first."""
    first: dict[int, str] = {}
    for entry in (await upstream.company_tickers()).value:
        first.setdefault(entry.cik, entry.ticker)
    return first


async def listed_companies(*, upstream: Upstream) -> dict[int, CompanyRef]:
    """Each listed company as the SEC's ticker file names it, with its first ticker."""
    listed: dict[int, CompanyRef] = {}
    for entry in (await upstream.company_tickers()).value:
        if entry.cik not in listed:
            listed[entry.cik] = CompanyRef(cik=entry.cik, name=entry.title, ticker=entry.ticker)
    return listed


def normalize_ticker(ticker: str) -> str:
    """As the SEC writes it: upper case, a class after a dash (`BRK.B` is `BRK-B`)."""
    return ticker.strip().upper().replace(".", "-").replace("/", "-")
