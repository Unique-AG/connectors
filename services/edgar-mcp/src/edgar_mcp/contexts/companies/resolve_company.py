import re

from edgar_mcp.contexts.companies.models import CompanyNotFoundError
from edgar_mcp.upstream import FundTicker
from edgar_mcp.upstream import Upstream

_CIK = re.compile(r"(?:CIK)?0*(\d{1,10})", re.IGNORECASE)
# Every symbol in the SEC's fund file is 2 to 7 letters or digits. A longer query is a name.
_FUND_SYMBOL = re.compile(r"[A-Z0-9]{2,7}")


async def resolve_cik(*, upstream: Upstream, company: str) -> int:
    """The CIK of `company`, given as a ticker (`AAPL`, `BRK.B`, the fund `VTSAX`) or a CIK
    (`320193`, `0000320193`). A ticker is looked up in the SEC's ticker file, then in its fund
    file; a CIK is taken as it is, and whoever reads its filings finds out whether it exists.
    """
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
    """The fund share class whose symbol is `ticker`, already normalized. The fund file is read
    only for a ticker shaped like a fund symbol.
    """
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


def normalize_ticker(ticker: str) -> str:
    """As the SEC writes it: upper case, a class after a dash (`BRK.B` is `BRK-B`)."""
    return ticker.strip().upper().replace(".", "-").replace("/", "-")
