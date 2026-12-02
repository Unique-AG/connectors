from collections import Counter
from datetime import date
from datetime import timedelta

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import normalize_ticker
from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.filings import InvalidCursorError
from edgar_mcp.contexts.holdings.discovery import find_latest_filings
from edgar_mcp.contexts.holdings.discovery import find_period_filings
from edgar_mcp.contexts.holdings.paging import decode_cursor
from edgar_mcp.contexts.holdings.paging import encode_cursor
from edgar_mcp.contexts.holdings.paging import quarter_end
from edgar_mcp.contexts.holdings.paging import quarter_name
from edgar_mcp.contexts.holdings.paging import read_cursor
from edgar_mcp.upstream import FundTicker
from edgar_mcp.upstream import NportHolding
from edgar_mcp.upstream import NportReport
from edgar_mcp.upstream import SERIES_ID
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

_FORM = "NPORT-P"
_AMENDMENT = "NPORT-P/A"
# A fund files a quarter's report within 60 days of its last month.
_DUE_DAYS = 60
_FILED_WITHIN = timedelta(days=75)
_QUARTER = timedelta(days=92)
# How many of a series' filings a call reads at most to find a quarter's report.
_REPORTS_TRIED = 3
# How many later amendments of a series a call checks for the period they amend.
_AMENDMENTS_CHECKED = 3
_FILINGS_READ = 40
# One fund files 4 reports a year: more than 6 originals in 400 days are several funds'.
_CADENCE = timedelta(days=400)
_ONE_FUND_AT_MOST = 6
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


class _Found(BaseModel):
    """The fund as far as it is known, and its report when one was read for the question."""

    trust: CompanyRef
    # Null when no report of the fund was read.
    name: str | None
    series_id: str | None
    tickers: list[str]
    filing: _Candidate | None
    report: NportReport | None
    reason: str | None
    notes: list[str]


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
    pinned = _pinned(cursor) if cursor and period is None else None
    classes = (await upstream.fund_tickers()).value
    series_id = _series_of(fund, classes=classes)
    if series_id is not None:
        found = await _series_report(
            upstream,
            fund=fund,
            series_id=series_id,
            classes=classes,
            period=period,
            pinned=pinned,
        )
    else:
        found = await _trust_report(
            upstream, fund=fund, classes=classes, period=period, pinned=pinned
        )
    quarter_asked = quarter_name(period) if period else None
    if found.filing is None or found.report is None:
        return FundHoldingsResult(
            fund=FundRef(
                name=found.name,
                series_id=found.series_id,
                trust=found.trust,
                tickers=found.tickers,
            ),
            quarter=quarter_asked,
            filing=None,
            net_assets_usd=None,
            total_assets_usd=None,
            holdings_count=0,
            holdings=[],
            next_cursor=None,
            reason=found.reason,
            notes=found.notes,
        )
    return _holdings(
        found,
        filing=found.filing,
        report=found.report,
        limit=limit,
        cursor=cursor,
        latest=period is None,
    )


def _pinned(cursor: str) -> str | None:
    """The accession of the report a latest-report cursor pages through; None for a quarter's."""
    read = read_cursor(cursor)
    return read.accession if read.latest else None


async def _series_report(
    upstream: Upstream,
    *,
    fund: str,
    series_id: str,
    classes: list[FundTicker],
    period: date | None,
    pinned: str | None,
) -> _Found:
    """A series' report, found through its own filing feed, whose filings give no period."""
    tickers = [entry.symbol for entry in classes if entry.series_id == series_id]
    feed = (await upstream.series_filings(series_id, form=_FORM)).value
    if feed is None:
        # The SEC answers an unknown series with a page, and sometimes a known one too.
        if tickers:
            raise UpstreamError(
                "The SEC answered with a page instead of the fund's filing feed. Try again shortly."
            )
        raise FundNotFoundError(fund)
    trust = CompanyRef(cik=feed.trust_cik, name=feed.trust_name, ticker=None)
    candidates = [
        _Candidate(accession=filing.accession, form=filing.form, filed=filing.filed, period=None)
        for filing in feed.filings
        if filing.form.startswith(_FORM)
    ]
    originals = [candidate for candidate in candidates if candidate.form == _FORM]
    found = _Found(
        trust=trust,
        name=None,
        series_id=series_id,
        tickers=tickers,
        filing=None,
        report=None,
        reason="no_matching_filings",
        notes=[],
    )
    if not originals:
        label = f"The series {series_id}{f' ({", ".join(tickers)})' if tickers else ''}"
        if len(feed.filings) >= _FILINGS_READ:
            return found.model_copy(
                update={
                    "reason": "not_searched",
                    "notes": [
                        f"{label} of {trust.name}: its {_FILINGS_READ} newest N-PORT filings, "
                        f"back to {feed.filings[-1].filed.isoformat()}, are all amendments; "
                        "older ones, its N-PORT-P among them, were not read."
                    ],
                }
            )
        return found.model_copy(
            update={
                "notes": [
                    f"{label} of {trust.name} has filed no N-PORT-P. A money market fund files "
                    "Form N-MFP instead, which this tool doesn't read."
                ]
            }
        )
    if period is None:
        chosen = _latest_report(originals, pinned=pinned)
        report = await upstream.nport_report(trust.cik, chosen.accession)
        series = await _series_found(upstream, found, candidates, chosen=chosen, report=report)
        return _with_newer_note(series, newest=originals[0])
    first_day = _quarter_start(period)
    likely = _originals_first(
        [
            candidate
            for candidate in candidates
            if first_day < candidate.filed <= period + _FILED_WITHIN
        ]
    )
    for candidate in likely[:_REPORTS_TRIED]:
        report = await upstream.nport_report(trust.cik, candidate.accession)
        if first_day <= report.period <= period:
            return await _series_found(upstream, found, candidates, chosen=candidate, report=report)
    latest = await upstream.nport_report(trust.cik, originals[0].accession)
    if first_day <= latest.period <= period:
        # Filed after the window: a late report is still the quarter's.
        return await _series_found(upstream, found, candidates, chosen=originals[0], report=latest)
    # A late report is read from the oldest original filed after the window.
    late = sorted(
        (
            candidate
            for candidate in originals[1:]
            if period + _FILED_WITHIN < candidate.filed <= period + _FILED_WITHIN + _QUARTER
        ),
        key=lambda candidate: candidate.filed,
    )
    if late:
        report = await upstream.nport_report(trust.cik, late[0].accession)
        if first_day <= report.period <= period:
            return await _series_found(upstream, found, candidates, chosen=late[0], report=report)
    return _series_without_report(
        found,
        period=period,
        name=latest.series_name or latest.registrant,
        latest=latest.period,
        first_filed=originals[-1].filed,
        reached=candidates[-1].filed if len(feed.filings) >= _FILINGS_READ else None,
        unread=max(0, len(likely) - _REPORTS_TRIED),
        late_unread=late[1:],
    )


async def _series_found(
    upstream: Upstream,
    found: _Found,
    candidates: list[_Candidate],
    *,
    chosen: _Candidate,
    report: NportReport,
) -> _Found:
    later = [
        candidate
        for candidate in reversed(candidates)
        if candidate.form == _AMENDMENT
        and candidate.filed >= chosen.filed
        and candidate.accession != chosen.accession
    ]
    return found.model_copy(
        update={
            "name": report.series_name or report.registrant or found.trust.name,
            "series_id": report.series_id or found.series_id,
            "filing": chosen,
            "report": report,
            "reason": None,
            "notes": _amendment_chosen(chosen)
            + await _series_amendment_notes(upstream, later, cik=found.trust.cik, report=report),
        }
    )


def _series_without_report(
    found: _Found,
    *,
    period: date,
    name: str,
    latest: date,
    first_filed: date,
    reached: date | None,
    unread: int,
    late_unread: list[_Candidate],
) -> _Found:
    """Why a series has no report for the quarter ending `period`, with what is known of it."""
    quarter = quarter_name(period)
    reason = "no_matching_filings"
    if latest < period:
        note = _not_filed(name, period=period, latest=latest)
    elif reached is not None and reached > _quarter_start(period):
        reason = "not_searched"
        note = (
            f"{name}'s {_FILINGS_READ} newest N-PORT filings go back to {reached.isoformat()}; "
            f"older ones were not read. list_filings with company `{found.trust.cik}`, forms "
            f"`{_FORM}` and these dates lists the reports {found.trust.name} files for its funds."
        )
    elif period + _FILED_WITHIN < first_filed:
        note = (
            f"{name} filed no N-PORT-P for {quarter}: its first public one was filed "
            f"{first_filed.isoformat()}."
        )
    elif unread:
        reason = "not_searched"
        note = (
            f"{name}'s N-PORT-P for {quarter} was not among the {_REPORTS_TRIED} reports read; "
            f"{unread} more filed from {_quarter_start(period).isoformat()} to "
            f"{(period + _FILED_WITHIN).isoformat()} were not read. get_filing reads them."
        )
    elif late_unread:
        reason = "not_searched"
        note = (
            f"{name}'s N-PORT-P for {quarter} was not among the reports read; "
            f"{len(late_unread)} more filed late, from {late_unread[0].filed.isoformat()} to "
            f"{late_unread[-1].filed.isoformat()}, were not read. get_filing reads them."
        )
    else:
        note = f"{name} filed no N-PORT-P for {quarter}. Its latest is for {latest.isoformat()}."
    return found.model_copy(update={"name": name, "reason": reason, "notes": [note]})


async def _series_amendment_notes(
    upstream: Upstream, later: list[_Candidate], *, cik: int, report: NportReport
) -> list[str]:
    """The amendments filed after `report` that amend it, from their index pages' periods."""
    notes: list[str] = []
    for amendment in later[:_AMENDMENTS_CHECKED]:
        index = (await upstream.filing_index(cik, amendment.accession)).value
        if index.period == report.period:
            notes.append(_amends(amendment))
    unchecked = later[_AMENDMENTS_CHECKED:]
    if unchecked:
        notes.append(
            f"{len(unchecked)} more amendments filed after this report, from "
            f"{unchecked[0].filed.isoformat()} to {unchecked[-1].filed.isoformat()}, were not "
            "checked; one may amend it. get_filing reads them."
        )
    return notes


async def _trust_report(
    upstream: Upstream,
    *,
    fund: str,
    classes: list[FundTicker],
    period: date | None,
    pinned: str | None,
) -> _Found:
    """The report of a trust that is one fund, found through its filing list."""
    latest = await find_latest_filings(
        upstream=upstream,
        company=fund,
        forms=[_FORM],
        enough=lambda filings: any(filing.form == _FORM for filing in filings),
        listed=_FILINGS_READ,
    )
    trust = latest.company
    found = _Found(
        trust=trust,
        name=trust.name,
        series_id=None,
        tickers=[trust.ticker] if trust.ticker else [],
        filing=None,
        report=None,
        reason="no_matching_filings",
        notes=[],
    )
    several = _several_funds(trust, filings=latest.filings)
    if several is not None:
        return found.model_copy(update={"reason": "several_funds", "notes": [several]})
    # Latest period first: an original filed late for an old period is not the latest report.
    originals = sorted(
        (filing for filing in latest.filings if filing.form == _FORM),
        key=lambda filing: (filing.period or filing.filed, filing.filed),
        reverse=True,
    )
    if period is None:
        if originals or pinned is not None:
            chosen = _latest_report(originals, pinned=pinned)
            trust_found = await _trust_found(
                upstream, found, latest.filings, chosen=chosen, classes=classes
            )
            return _with_newer_note(trust_found, newest=originals[0])
        if latest.unread_until is not None:
            return found.model_copy(
                update={
                    "reason": "not_searched",
                    "notes": [
                        f"{trust.name}'s filings back to {latest.unread_until.isoformat()} hold "
                        "no N-PORT-P; older ones were not read. Pass a quarter to read that "
                        "quarter's."
                    ],
                }
            )
        return found.model_copy(update={"notes": [_NOT_A_FUND.format(name=trust.name)]})
    period_filings = await find_period_filings(
        upstream=upstream,
        company=str(trust.cik),
        forms=[_FORM],
        period=period,
        due_within=_FILED_WITHIN,
        period_from=_quarter_start(period),
    )
    unread_notes = period_filings.unread_notes(_FORM)
    reports = _originals_first(period_filings.filings)
    if reports:
        chosen = await _trust_found(
            upstream, found, period_filings.filings, chosen=reports[0], classes=classes
        )
        return chosen.model_copy(update={"notes": [*chosen.notes, *unread_notes]})
    if period_filings.window_unread_until is not None:
        return found.model_copy(update={"reason": "not_searched", "notes": unread_notes})
    reported = max((filing.period for filing in originals if filing.period), default=None)
    unread = period_filings.later_unread_until is not None
    if unread:
        lead = (
            f"{trust.name}'s N-PORT-P for {quarter_name(period)} was not found among the filings "
            "read."
        )
    elif reported is None:
        lead = _NOT_A_FUND.format(name=trust.name)
    elif reported < period:
        lead = _not_filed(trust.name, period=period, latest=reported)
    else:
        lead = (
            f"{trust.name} filed no N-PORT-P for {quarter_name(period)}. Its latest is for "
            f"{reported.isoformat()}."
        )
    return found.model_copy(
        update={
            "reason": "not_searched" if unread else "no_matching_filings",
            "notes": [lead, *unread_notes],
        }
    )


async def _trust_found(
    upstream: Upstream,
    found: _Found,
    filings: list[FilingRef],
    *,
    chosen: FilingRef,
    classes: list[FundTicker],
) -> _Found:
    report = await upstream.nport_report(found.trust.cik, chosen.accession)
    tickers = [entry.symbol for entry in classes if entry.series_id == report.series_id]
    later = [
        filing
        for filing in reversed(filings)
        if filing.form == _AMENDMENT
        and filing.period == chosen.period
        and filing.filed >= chosen.filed
        and filing.accession != chosen.accession
    ]
    return found.model_copy(
        update={
            "name": report.series_name or report.registrant or found.trust.name,
            "series_id": report.series_id,
            "tickers": tickers if report.series_id and tickers else found.tickers,
            "filing": _Candidate(
                accession=chosen.accession,
                form=chosen.form,
                filed=chosen.filed,
                period=chosen.period,
            ),
            "report": report,
            "reason": None,
            "notes": _amendment_chosen(chosen) + [_amends(filing) for filing in later],
        }
    )


def _several_funds(trust: CompanyRef, *, filings: list[FilingRef]) -> str | None:
    """A note when the trust files for several funds, by its newest period or its cadence."""
    originals = [filing for filing in filings if filing.form == _FORM]
    if not originals:
        return None
    newest = originals[0]
    same_period = sum(1 for filing in originals if filing.period == newest.period)
    recent = sum(1 for filing in originals if filing.filed > newest.filed - _CADENCE)
    if same_period > 1:
        count = f"at least {same_period}" if len(filings) >= _FILINGS_READ else str(same_period)
    elif recent > _ONE_FUND_AT_MOST:
        count = "several"
    else:
        return None
    return (
        f"{trust.name} files N-PORT for {count} funds. Pass the fund's ticker or series id "
        "instead; find_company gives a fund's ticker."
    )


def _latest_report[T: (_Candidate, FilingRef)](originals: list[T], *, pinned: str | None) -> T:
    """The first of `originals`, latest first, or the one a latest-report cursor pages through."""
    if pinned is None:
        return originals[0]
    chosen = next((filing for filing in originals if filing.accession == pinned), None)
    if chosen is None:
        raise InvalidCursorError
    return chosen


def _with_newer_note(found: _Found, *, newest: _Candidate | FilingRef) -> _Found:
    """`found`, with a note when a newer original was filed after the report it pages through."""
    assert found.filing is not None, "A found report has its filing"
    if newest.accession == found.filing.accession:
        return found
    note = (
        f"A newer N-PORT-P, filed {newest.filed.isoformat()}, was filed after this report's first "
        "page; this page continues the report the cursor began. Call again without `cursor` to "
        "read the newer one."
    )
    return found.model_copy(update={"notes": [note, *found.notes]})


def _originals_first[T: (_Candidate, FilingRef)](filings: list[T]) -> list[T]:
    """Originals before amendments, each newest first: an amendment can correct an old report."""
    return [filing for filing in filings if filing.form == _FORM] + [
        filing for filing in filings if filing.form != _FORM
    ]


def _not_filed(name: str, *, period: date, latest: date) -> str:
    due = period + timedelta(days=_DUE_DAYS)
    return (
        f"{name}'s N-PORT-P for {quarter_name(period)} is due within {_DUE_DAYS} days of its "
        f"fiscal quarter's end, by {due.isoformat()} at the latest, and has not been filed. "
        f"Its latest is for {latest.isoformat()}."
    )


def _amendment_chosen(chosen: _Candidate | FilingRef) -> list[str]:
    """A note when the period's original was not among the filings read, so an amendment answers."""
    if chosen.form != _AMENDMENT:
        return []
    return [
        f"This is the amendment {chosen.accession}, filed {chosen.filed.isoformat()}: the "
        "original report for this period was not among the filings read."
    ]


def _amends(amendment: _Candidate | FilingRef) -> str:
    return (
        f"The amendment {amendment.accession}, filed {amendment.filed.isoformat()}, amends this "
        "report and is not included: read it with get_filing."
    )


def _quarter_start(period: date) -> date:
    return date(period.year, period.month - 2, 1)


def _series_of(fund: str, *, classes: list[FundTicker]) -> str | None:
    text = fund.strip().upper()
    if SERIES_ID.fullmatch(text):
        return text
    ticker = normalize_ticker(text)
    return next((entry.series_id for entry in classes if entry.symbol == ticker), None)


def _holdings(
    found: _Found,
    *,
    filing: _Candidate,
    report: NportReport,
    limit: int,
    cursor: str | None,
    latest: bool,
) -> FundHoldingsResult:
    name = found.name or found.trust.name
    filing_ref = _filing_ref(filing, cik=found.trust.cik, name=name, period=report.period)
    titles = _titles(report.holdings, prefix=f"{name} {filing.form} {report.period.isoformat()}")
    holdings = sorted(
        (
            _holding(row, title=title, url=filing_ref.url)
            for row, title in zip(report.holdings, titles, strict=True)
        ),
        key=lambda row: -(row.value_usd or 0.0),
    )
    offset = decode_cursor(cursor, accession=filing.accession) if cursor else 0
    page = holdings[offset : offset + limit]
    end = offset + len(page)
    derivatives = any(row.asset_category == _DERIVATIVE for row in report.holdings)
    return FundHoldingsResult(
        fund=FundRef(
            name=name, series_id=found.series_id, trust=found.trust, tickers=found.tickers
        ),
        quarter=quarter_name(report.period),
        filing=filing_ref,
        net_assets_usd=report.net_assets,
        total_assets_usd=report.total_assets,
        holdings_count=len(holdings),
        holdings=page,
        next_cursor=(
            encode_cursor(filing.accession, offset=end, latest=latest)
            if end < len(holdings)
            else None
        ),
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
            *found.notes,
        ],
    )


def _titles(rows: list[NportHolding], *, prefix: str) -> list[str]:
    """Unique titles per holding: issuer and identifier, then its row number if that repeats."""
    names = [
        f"{row.name or row.title or 'Unnamed holding'}"
        f"{f' ({row.identifier})' if row.identifier else ''}"
        for row in rows
    ]
    repeated = Counter(names)
    # A name that already reads like another's numbered title, `ABC, row 1`, is numbered too.
    numbered = {
        f"{name}, row {number}" for number, name in enumerate(names, start=1) if repeated[name] > 1
    }
    return [
        f"{prefix}: {name}{f', row {number}' if repeated[name] > 1 or name in numbered else ''}"
        for number, name in enumerate(names, start=1)
    ]


def _holding(row: NportHolding, *, title: str, url: str) -> FundHolding:
    return FundHolding(
        title=title,
        name=row.name,
        security=row.title,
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
        url=url,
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


_NOT_A_FUND = (
    "{name} has filed no N-PORT-P. Only registered funds file one; list_filings shows what it "
    "files."
)


class FundRef(BaseModel):
    name: str | None = Field(
        description="The fund, e.g. `VANGUARD 500 INDEX FUND`; null when it has no N-PORT-P to "
        "read its name from."
    )
    series_id: str | None = Field(
        description="The SEC's id of the fund, e.g. `S000002839`; null for a trust that is "
        "one fund, such as SPY's."
    )
    trust: CompanyRef = Field(description="The registered trust that files for the fund.")
    tickers: list[str] = Field(description="The fund's share classes' tickers, e.g. `VOO`.")


class FundHolding(BaseModel):
    """One holding of the N-PORT report, a citation record."""

    title: str = Field(
        description="The fund, form, period and holding, unique within the report, e.g. "
        "`VANGUARD 500 INDEX FUND NPORT-P 2026-09-30: NVIDIA Corp (67066G104)`."
    )
    name: str | None = Field(
        description="The issuer, e.g. `NVIDIA Corp`; for a derivative without one, its title."
    )
    security: str | None = Field(description="The security, as the fund names it.")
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
    url: str = Field(description="The filing's index page on sec.gov.")


class FundHoldingsResult(BaseModel):
    fund: FundRef = Field(description="The fund whose report this is.")
    quarter: str | None = Field(
        description="The calendar quarter the report falls in, or the quarter asked for."
    )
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
        "`not_searched` when the filings read end before the quarter's (notes give the dates), "
        "`several_funds` for a trust that files for several funds; otherwise null."
    )
    notes: list[str] = Field(description="How to read the result.")
