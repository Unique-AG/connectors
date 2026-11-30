import re

from edgar_mcp.contexts.companies.models import CompanyNotFoundError
from edgar_mcp.upstream import Upstream

_CIK = re.compile(r"(?:CIK)?0*(\d{1,10})", re.IGNORECASE)


async def resolve_cik(*, upstream: Upstream, company: str) -> int:
    """The CIK of `company`, given as a ticker (`AAPL`, `BRK.B`) or a CIK (`320193`,
    `0000320193`). A ticker is looked up in the SEC's ticker file; a CIK is taken as it is, and
    whoever reads its filings finds out whether it exists.
    """
    text = company.strip()
    if match := _CIK.fullmatch(text):
        return int(match.group(1))
    ticker = normalize_ticker(text)
    for entry in (await upstream.company_tickers()).value:
        if entry.ticker == ticker:
            return entry.cik
    raise CompanyNotFoundError(company)


async def main_tickers(*, upstream: Upstream) -> dict[int, str]:
    """Each listed company's first ticker in the SEC's file, which lists its main class first."""
    first: dict[int, str] = {}
    for entry in (await upstream.company_tickers()).value:
        first.setdefault(entry.cik, entry.ticker)
    return first


def normalize_ticker(ticker: str) -> str:
    """As the SEC writes it: upper case, a class after a dash (`BRK.B` is `BRK-B`)."""
    return ticker.strip().upper().replace(".", "-").replace("/", "-")
