from datetime import date
from datetime import timedelta

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import normalize_ticker
from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.filings import list_filings
from edgar_mcp.contexts.holdings.paging import decode_cursor
from edgar_mcp.contexts.holdings.paging import encode_cursor
from edgar_mcp.contexts.holdings.paging import quarter_end
from edgar_mcp.contexts.holdings.paging import quarter_name
from edgar_mcp.upstream import FundTicker
from edgar_mcp.upstream import NportHolding
from edgar_mcp.upstream import NportReport
from edgar_mcp.upstream import SERIES_ID
from edgar_mcp.upstream import Upstream

_FORM = "NPORT-P"
# A fund files a quarter's report within 60 days of its last month.
_FILED_WITHIN = timedelta(days=75)
# How many of a series' filings a call reads at most to find a quarter's report.
_REPORTS_TRIED = 3
_FILINGS_READ = 40
_DERIVATIVE = "DE"


class FundNotFoundError(Exception):
    def __init__(self, fund: str) -> None:
        super().__init__(
            f"No fund with the ticker, series id or CIK '{fund}' in EDGAR. Use find_company to "
            "look it up by name or ticker."
        )


class _Candidate(BaseModel):
    accession: str
    form: str
    filed: date
    # Known from the filing list for a trust; read from the report for a series.
    period: date | None


async def get_fund_holdings(
    *,
    upstream: Upstream,
    fund: str,
    quarter: str | None,
    limit: int,
    cursor: str | None,
) -> FundHoldingsResult:
    """A fund's N-PORT-P holdings for `quarter` or the latest, `limit` at a time from `cursor`."""
    period = quarter_end(quarter) if quarter else None
    classes = (await upstream.fund_tickers()).value
    series_id = _series_of(fund, classes=classes)
    if series_id is not None:
        feed = (await upstream.series_filings(series_id, form=_FORM)).value
        if feed is None:
            raise FundNotFoundError(fund)
        trust = CompanyRef(cik=feed.trust_cik, name=feed.trust_name, ticker=None)
        candidates = [
            _Candidate(
                accession=filing.accession, form=filing.form, filed=filing.filed, period=None
            )
            for filing in feed.filings
            if filing.form.startswith(_FORM)
        ]
    else:
        listed = await list_filings(
            upstream=upstream,
            company=fund,
            forms=[_FORM],
            since=None,
            until=None,
            cursor=None,
            limit=_FILINGS_READ,
        )
        trust = listed.company
        candidates = [
            _Candidate(
                accession=filing.accession,
                form=filing.form,
                filed=filing.filed,
                period=filing.period,
            )
            for filing in listed.filings
        ]
        if (funds := _funds_reported(candidates)) > 1:
            count = f"at least {funds}" if len(candidates) >= _FILINGS_READ else funds
            return _no_report(
                trust,
                reason="several_funds",
                note=f"{trust.name} files N-PORT for {count} funds. Pass the fund's ticker or "
                "series id instead; find_company gives a fund's ticker.",
            )
    found = await _report_for(upstream, candidates, cik=trust.cik, period=period)
    if found is None:
        when = f" for {quarter_name(period)}" if period else ""
        return _no_report(
            trust,
            reason="no_matching_filings",
            note=f"{trust.name} filed no N-PORT-P{when} among its latest {len(candidates)} "
            "filings. Only registered funds file one; list_filings shows what it files.",
        )
    filing, report = found
    holdings = sorted(
        (_holding(row) for row in report.holdings), key=lambda row: -(row.value_usd or 0.0)
    )
    offset = decode_cursor(cursor, accession=filing.accession) if cursor else 0
    page = holdings[offset : offset + limit]
    end = offset + len(page)
    name = report.series_name or report.registrant or trust.name
    derivatives = any(row.asset_category == _DERIVATIVE for row in report.holdings)
    return FundHoldingsResult(
        fund=FundRef(
            name=name,
            series_id=report.series_id,
            trust=trust,
            tickers=[entry.symbol for entry in classes if entry.series_id == report.series_id]
            if report.series_id
            else [ticker for ticker in [trust.ticker] if ticker],
        ),
        quarter=quarter_name(report.period),
        filing=_filing_ref(filing, cik=trust.cik, name=name, period=report.period),
        net_assets_usd=report.net_assets,
        total_assets_usd=report.total_assets,
        holdings_count=len(holdings),
        holdings=page,
        next_cursor=encode_cursor(filing.accession, offset=end) if end < len(holdings) else None,
        reason=None,
        notes=[
            f"Holdings as of {report.period.isoformat()}, filed {filing.filed.isoformat()}. "
            "Funds make public the N-PORT for each fiscal quarter's last month, up to 60 days "
            "after it.",
            "`pct_of_net_assets` is in percent: 8.4 means 8.4% of the fund's net assets.",
            *(
                [
                    "For a derivative (`asset_category` `DE`), `value_usd` is its fair value: "
                    "for a future or a swap, its unrealized gain or loss, not its exposure."
                ]
                if derivatives
                else []
            ),
        ],
    )


def _series_of(fund: str, *, classes: list[FundTicker]) -> str | None:
    text = fund.strip().upper()
    if SERIES_ID.fullmatch(text):
        return text
    ticker = normalize_ticker(text)
    return next((entry.series_id for entry in classes if entry.symbol == ticker), None)


def _funds_reported(candidates: list[_Candidate]) -> int:
    """How many funds a trust files for: its original reports for the latest period."""
    originals = [candidate for candidate in candidates if not candidate.form.endswith("/A")]
    latest = originals[0].period if originals else None
    return sum(1 for candidate in originals if candidate.period == latest) if latest else 0


async def _report_for(
    upstream: Upstream, candidates: list[_Candidate], *, cik: int, period: date | None
) -> tuple[_Candidate, NportReport] | None:
    """The newest original report, or the newest one of the quarter ending `period`."""
    if period is None:
        # An amendment can correct an old report, so the latest is the newest original.
        originals = [candidate for candidate in candidates if not candidate.form.endswith("/A")]
        latest = (originals or candidates or [None])[0]
        return (latest, await _read(upstream, latest, cik=cik)) if latest else None
    first_day = date(period.year, period.month - 2, 1)

    def in_quarter(day: date) -> bool:
        return first_day <= day <= period

    likely = [
        candidate
        for candidate in candidates
        if (
            in_quarter(candidate.period)
            if candidate.period is not None
            else first_day < candidate.filed <= period + _FILED_WITHIN
        )
    ]
    for candidate in likely[:_REPORTS_TRIED]:
        report = await _read(upstream, candidate, cik=cik)
        if in_quarter(report.period):
            return candidate, report
    return None


async def _read(upstream: Upstream, candidate: _Candidate, *, cik: int) -> NportReport:
    return await upstream.nport_report(cik, candidate.accession)


def _holding(row: NportHolding) -> FundHolding:
    return FundHolding(
        name=row.name,
        title=row.title,
        cusip=row.cusip,
        isin=row.isin,
        balance=row.balance,
        units=row.units,
        currency=row.currency,
        exchange_rate=row.exchange_rate,
        value_usd=row.value_usd,
        pct_of_net_assets=row.percent,
        asset_category=row.asset_category,
        issuer_category=row.issuer_category,
        country=row.country,
    )


def _filing_ref(filing: _Candidate, *, cik: int, name: str, period: date) -> FilingRef:
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{filing.accession.replace('-', '')}"
    return FilingRef(
        title=f"{name} {filing.form}, {filing.filed.isoformat()}",
        accession=filing.accession,
        form=filing.form,
        filed=filing.filed,
        period=period,
        items=[],
        description=None,
        url=f"{folder}/{filing.accession}-index.htm",
        document_url=f"{folder}/primary_doc.xml",
    )


def _no_report(trust: CompanyRef, *, reason: str, note: str) -> FundHoldingsResult:
    return FundHoldingsResult(
        fund=FundRef(name=trust.name, series_id=None, trust=trust, tickers=[]),
        quarter=None,
        filing=None,
        net_assets_usd=None,
        total_assets_usd=None,
        holdings_count=0,
        holdings=[],
        next_cursor=None,
        reason=reason,
        notes=[note],
    )


class FundRef(BaseModel):
    name: str = Field(description="The fund, e.g. `VANGUARD 500 INDEX FUND`.")
    series_id: str | None = Field(
        description="The SEC's id of the fund, e.g. `S000002839`; null for a trust that is "
        "one fund, such as SPY's."
    )
    trust: CompanyRef = Field(description="The registered trust that files for the fund.")
    tickers: list[str] = Field(description="The fund's share classes' tickers, e.g. `VOO`.")


class FundHolding(BaseModel):
    """One holding of the N-PORT report."""

    name: str | None = Field(
        description="The issuer, e.g. `NVIDIA Corp`; for a derivative without one, its title."
    )
    title: str | None = Field(description="The security, as the fund names it.")
    cusip: str | None = Field(description="Its CUSIP, when it has one.")
    isin: str | None = Field(description="Its ISIN, when the fund gives one.")
    balance: float | None = Field(description="How many shares, units or principal amount.")
    units: str | None = Field(
        description="What `balance` counts: `NS` shares, `PA` principal amount, `NC` contracts, "
        "`OU` other units."
    )
    currency: str | None = Field(
        description="The currency it is denominated in, which a `PA` balance is in, e.g. `JPY`."
    )
    exchange_rate: float | None = Field(
        description="Units of `currency` per dollar that the report used; null for dollars."
    )
    value_usd: float | None = Field(
        description="Its value at the period's end, in dollars, which for a future or a swap is "
        "its unrealized gain or loss; null when the report gives none."
    )
    pct_of_net_assets: float | None = Field(
        description="Its value as a percent of the fund's net assets: 8.4 means 8.4%."
    )
    asset_category: str | None = Field(
        description="`EC` equity, `DBT` debt, `STIV` short-term investment vehicle, `DE` "
        "derivative, other N-PORT codes, or `OTHER: ` and the fund's own description."
    )
    issuer_category: str | None = Field(
        description="`CORP` corporate, `UST` US Treasury, `USGA` US agency, `RF` registered "
        "fund, other N-PORT codes, or `OTHER: ` and the fund's own description, e.g. `OTHER: REIT`."
    )
    country: str | None = Field(
        description="The issuer's country, as an ISO code; null when the report gives none."
    )


class FundHoldingsResult(BaseModel):
    fund: FundRef = Field(description="The fund whose report this is.")
    quarter: str | None = Field(description="The calendar quarter the report falls in.")
    filing: FilingRef | None = Field(
        description="The N-PORT-P read, with its link; null when there is none."
    )
    net_assets_usd: float | None = Field(description="The fund's net assets, in dollars.")
    total_assets_usd: float | None = Field(description="Its total assets, in dollars.")
    holdings_count: int = Field(description="How many holdings the report lists.")
    holdings: list[FundHolding] = Field(description="This page of holdings, largest value first.")
    next_cursor: str | None = Field(
        description="Pass it as `cursor`, with the same fund and quarter, for the next holdings; "
        "null after the last."
    )
    reason: str | None = Field(
        description="`no_matching_filings` when there is no N-PORT-P for the quarter, "
        "`several_funds` for a trust that files for several funds; otherwise null."
    )
    notes: list[str] = Field(description="How to read the result.")
