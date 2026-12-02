from collections import Counter
from datetime import date
from datetime import timedelta

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.holdings.discovery import find_latest_filings
from edgar_mcp.contexts.holdings.discovery import find_period_filings
from edgar_mcp.contexts.holdings.discovery import LatestFilings
from edgar_mcp.contexts.holdings.discovery import PeriodFilings
from edgar_mcp.contexts.holdings.paging import decode_cursor
from edgar_mcp.contexts.holdings.paging import encode_cursor
from edgar_mcp.contexts.holdings.paging import quarter_end
from edgar_mcp.contexts.holdings.paging import quarter_name
from edgar_mcp.upstream import FilingIndex
from edgar_mcp.upstream import ThirteenFCover
from edgar_mcp.upstream import ThirteenFHolding
from edgar_mcp.upstream import Upstream

# 13F filings since this day give values in dollars; earlier ones in thousands.
_DOLLARS_SINCE = date(2023, 1, 3)
_REPORT = "13F-HR"
_NOTICE = "13F-NT"
_FORMS = [_REPORT, _NOTICE]
_RESTATEMENT = "RESTATEMENT"
_COMBINATION = "13F COMBINATION REPORT"
# Thousands written as dollars, by edgartools' rule: most share rows imply a price under $1, and
# outside its 0.35-0.65 band, where the share is a coin flip.
_SUB_DOLLAR_SHARE = 0.65
_DUE_DAYS = 45
_SATURDAY = 5
# The days after a quarter's end searched first: its due date, plus weekends and late filers.
_DUE_WITHIN = timedelta(days=50)


async def get_institutional_holdings(
    *,
    upstream: Upstream,
    manager: str,
    quarter: str | None,
    limit: int,
    cursor: str | None,
) -> InstitutionalHoldingsResult:
    """What `manager` reported holding on Form 13F-HR for `quarter`, the latest when None."""
    company = manager
    notes: list[str] = []
    if quarter is None:
        latest = await find_latest_filings(
            upstream=upstream, company=manager, forms=_FORMS, enough=_latest_quarter_known
        )
        period = _latest_reported(latest.filings)
        if period is None or (
            latest.unread_until is not None and not _latest_quarter_known(latest.filings)
        ):
            return _no_latest_report(latest, reported=period)
        company = str(latest.company.cik)
        notes.extend(_notices_since(latest, period))
    else:
        period = quarter_end(quarter)
    found = await find_period_filings(
        upstream=upstream, company=company, forms=_FORMS, period=period, due_within=_DUE_WITHIN
    )
    reports = [filing for filing in found.filings if filing.form.startswith(_REPORT)]
    quarter_reports = await _report_for_quarter(upstream, reports, cik=found.company.cik)
    chosen = quarter_reports.chosen
    notes.extend(quarter_reports.notes())
    notes.extend(found.unread_notes(_REPORT))
    if chosen is None:
        return await _no_report(upstream, found, notes=notes, amendments=quarter_reports)
    index = (await upstream.filing_index(found.company.cik, chosen.accession)).value
    table = _information_table(index)
    if table is None:
        return InstitutionalHoldingsResult(
            manager=found.company,
            quarter=quarter_name(period),
            filing=chosen,
            total_value_usd=None,
            positions_count=0,
            positions=[],
            next_cursor=None,
            reason="not_structured",
            notes=[
                *notes,
                "This 13F has no structured information table (filed before 2013 or on paper). "
                "Read it with get_filing.",
            ],
        )
    rows = await upstream.thirteen_f_table(found.company.cik, chosen.accession, table)
    scale = 1 if chosen.filed >= _DOLLARS_SINCE else 1000
    if scale != 1:
        notes.append("This 13F reported values in thousands of dollars; they are shown in dollars.")
    notes.extend(_unit_evidence(rows) if scale == 1 else [])
    primary = _primary_document(index)
    if primary is not None:
        cover = await upstream.thirteen_f_cover(found.company.cik, chosen.accession, primary)
        notes.extend(_cover_notes(cover, rows, manager=found.company.name, scale=scale))
    titles = _titles(rows, prefix=f"{found.company.name} {chosen.form} {quarter_name(period)}")
    positions = sorted(
        (
            _position(row, title=title, url=chosen.url, scale=scale)
            for row, title in zip(rows, titles, strict=True)
        ),
        key=lambda row: -row.value_usd,
    )
    offset = decode_cursor(cursor, accession=chosen.accession) if cursor else 0
    page = positions[offset : offset + limit]
    end = offset + len(page)
    notes.append(
        "Each position is a row of the filing: the same security can appear in several rows, "
        "split by investment discretion or by the other managers it is reported for."
    )
    return InstitutionalHoldingsResult(
        manager=found.company,
        quarter=quarter_name(period),
        filing=chosen,
        total_value_usd=sum(position.value_usd for position in positions),
        positions_count=len(positions),
        positions=page,
        next_cursor=encode_cursor(chosen.accession, offset=end) if end < len(positions) else None,
        reason=None,
        notes=notes,
    )


def _unit_evidence(rows: list[ThirteenFHolding]) -> list[str]:
    """A note when share prices say a filing read as dollars was written in thousands."""
    prices = [
        row.value / row.amount
        for row in rows
        if row.amount_type == "SH" and row.put_call is None and row.amount > 0 and row.value > 0
    ]
    below = sum(price < 1 for price in prices)
    if not prices or below / len(prices) < _SUB_DOLLAR_SHARE:
        return []
    return [
        f"{below} of the {len(prices)} share rows imply a price under $1 a share, as values in "
        "thousands of dollars would: this filer may have written thousands, and the values may "
        "be 1,000 times too small."
    ]


def _cover_notes(
    cover: ThirteenFCover, rows: list[ThirteenFHolding], *, manager: str, scale: int
) -> list[str]:
    notes: list[str] = []
    if cover.confidential_omitted:
        notes.append(
            f"{manager} left out of this 13F positions it asked the SEC to keep confidential, so "
            "it is not the whole portfolio. They come later in an amendment that adds holdings, "
            "once confidential treatment ends."
        )
    if cover.report_type == _COMBINATION:
        others = cover.reporting_managers
        named = f": {', '.join(others[:5])}{' and others' if len(others) > 5 else ''}"
        notes.append(
            f"This is a combination report: other managers report part of {manager}'s holdings "
            f"in their own 13F-HR{named if others else ''}, so total_value_usd is not all it "
            "manages."
        )
    total = sum(row.value for row in rows)
    stated = (cover.entries, cover.total_value)
    if None not in stated and stated != (len(rows), total):
        notes.append(
            f"The 13F's summary page gives {_rows(cover.entries or 0)} worth "
            f"{(cover.total_value or 0) * scale:,} dollars; its information table, read here, has "
            f"{_rows(len(rows))} worth {total * scale:,} dollars."
        )
    return notes


def _rows(count: int) -> str:
    return f"{count:,} row{'' if count == 1 else 's'}"


def _latest_reported(filings: list[FilingRef]) -> date | None:
    """The latest quarter among the 13F-HR filings read, amendments included."""
    return max(
        (filing.period for filing in filings if filing.form.startswith(_REPORT) and filing.period),
        default=None,
    )


def _latest_quarter_known(filings: list[FilingRef]) -> bool:
    """Whether no older filing, filed before the next quarter ended, can report a later quarter."""
    reported = _latest_reported(filings)
    return reported is not None and filings[-1].filed < _next_quarter_end(reported)


def _next_quarter_end(day: date) -> date:
    return quarter_end(quarter_name(day + timedelta(days=1)))


def _notices_since(latest: LatestFilings, period: date) -> list[str]:
    later = sorted(
        filing.period
        for filing in latest.filings
        if filing.form.startswith(_NOTICE) and filing.period and filing.period > period
    )
    if not later:
        return []
    return [
        f"Since {quarter_name(later[0])}, {latest.company.name} files 13F-NT notices: its "
        "holdings are reported in another manager's 13F-HR, so this is its latest own report."
    ]


class _QuarterReports(BaseModel):
    """The report chosen for a quarter, and the newer amendments it leaves out."""

    # None when no original or restatement was found, only amendments that are not the report.
    chosen: FilingRef | None
    adding: list[FilingRef]
    # Amendments without an XML cover, or whose cover names no type.
    unknown: list[FilingRef]

    def notes(self) -> list[str]:
        return [
            f"The amendment {amendment.accession}, filed {amendment.filed.isoformat()}, adds "
            "holdings to this quarter's report and is not included: read it with get_filing."
            for amendment in self.adding
        ] + [
            f"The amendment {amendment.accession}, filed {amendment.filed.isoformat()}, has no "
            "structured cover page or names no amendment type, so whether it restates this "
            "quarter's report or adds to it is unknown. It is not included: read it with "
            "get_filing."
            for amendment in self.unknown
        ]


async def _report_for_quarter(
    upstream: Upstream, reports: list[FilingRef], *, cik: int
) -> _QuarterReports:
    """The newest original or restatement, reading `reports` newest first."""
    adding: list[FilingRef] = []
    unknown: list[FilingRef] = []
    for filing in reports:
        if not filing.form.endswith("/A"):
            return _QuarterReports(chosen=filing, adding=adding, unknown=unknown)
        kind = await _amendment_type(upstream, filing, cik=cik)
        if kind == _RESTATEMENT:
            return _QuarterReports(chosen=filing, adding=adding, unknown=unknown)
        (adding if kind is not None else unknown).append(filing)
    return _QuarterReports(chosen=None, adding=adding, unknown=unknown)


async def _amendment_type(upstream: Upstream, amendment: FilingRef, *, cik: int) -> str | None:
    """`RESTATEMENT` or `NEW HOLDINGS`; None when its cover is not XML or names no type."""
    index = (await upstream.filing_index(cik, amendment.accession)).value
    primary = _primary_document(index)
    if primary is None:
        return None
    cover = await upstream.thirteen_f_cover(cik, amendment.accession, primary)
    return cover.amendment_type or None


def _primary_document(index: FilingIndex) -> str | None:
    return next(
        (
            document.file
            for document in index.documents
            if document.type.startswith("13F-HR") and document.file.endswith(".xml")
        ),
        None,
    )


def _information_table(index: FilingIndex) -> str | None:
    return next(
        (
            document.file
            for document in index.documents
            if document.type == "INFORMATION TABLE" and document.file.endswith(".xml")
        ),
        None,
    )


def _titles(rows: list[ThirteenFHolding], *, prefix: str) -> list[str]:
    """A title per row, unique within the filing, since Unique merges citations by title and
    link: a repeated security adds its discretion and other managers, then its row number.
    """
    securities = [_security(row) for row in rows]
    repeated = Counter(securities)
    split = [
        f"{security} ({_split(row)})" if repeated[security] > 1 else security
        for security, row in zip(securities, rows, strict=True)
    ]
    still = Counter(split)
    return [
        f"{prefix}: {name}{f', row {number}' if still[name] > 1 else ''}"
        for number, name in enumerate(split, start=1)
    ]


def _security(row: ThirteenFHolding) -> str:
    return " ".join(part for part in (row.issuer, row.title_of_class, row.put_call) if part)


def _split(row: ThirteenFHolding) -> str:
    others = f", other managers {row.other_managers}" if row.other_managers else ""
    return f"{row.discretion}{others}"


def _position(row: ThirteenFHolding, *, title: str, url: str, scale: int) -> Position:
    return Position(
        title=title,
        issuer=row.issuer,
        title_of_class=row.title_of_class,
        cusip=row.cusip,
        value_usd=row.value * scale,
        shares=row.amount if row.amount_type == "SH" else None,
        principal_amount=row.amount if row.amount_type == "PRN" else None,
        put_call=row.put_call,
        discretion=row.discretion,
        other_managers=row.other_managers,
        voting_sole=row.voting_sole,
        voting_shared=row.voting_shared,
        voting_none=row.voting_none,
        url=url,
    )


async def _no_report(
    upstream: Upstream, found: PeriodFilings, *, notes: list[str], amendments: _QuarterReports
) -> InstitutionalHoldingsResult:
    """A quarter without a report read. "No report" only once every filing in range was read."""
    name = found.company.name
    quarter = quarter_name(found.period)
    if amendments.unknown:
        lead = (
            f"{name}'s 13F-HR for {quarter} was not found, only amendments to it, which the notes "
            "below describe."
        )
    elif amendments.adding:
        lead = (
            f"{name}'s 13F-HR for {quarter} was not found, only amendments that add holdings to "
            "it, which are not the quarter's whole report."
        )
    elif any(filing.form.startswith(_NOTICE) for filing in found.filings):
        lead = (
            f"{name} filed a 13F-NT notice for {quarter}: its holdings are reported in another "
            "manager's 13F-HR."
        )
    elif found.window_unread_until is not None:
        lead = None
    elif found.later_unread_until is not None:
        lead = f"{name}'s 13F-HR for {quarter} was not found among the filings read."
    else:
        latest = await find_latest_filings(
            upstream=upstream,
            company=str(found.company.cik),
            forms=_FORMS,
            enough=_latest_quarter_known,
        )
        lead = _not_filed(name, period=found.period, latest=latest)
    unread = found.window_unread_until is not None or found.later_unread_until is not None
    return _empty(
        found.company,
        quarter=quarter,
        reason="not_searched" if unread else "no_matching_filings",
        notes=[lead, *notes] if lead else notes,
    )


def _not_filed(name: str, *, period: date, latest: LatestFilings) -> str:
    quarter = quarter_name(period)
    reported = _latest_reported(latest.filings)
    if reported is None:
        if latest.unread_until is not None:
            return (
                f"{name} has filed no 13F-HR since {latest.unread_until.isoformat()}; its older "
                "filings were not read."
            )
        return _NOT_A_FILER.format(name=name)
    if reported < period:
        return (
            f"{name}'s 13F-HR for {quarter} is due by {_due_date(period).isoformat()}, 45 days "
            "after the quarter's end or the next business day, and has not been filed. Its "
            f"latest is {quarter_name(reported)}."
        )
    return f"{name} filed no 13F-HR for {quarter}. Its latest is {quarter_name(reported)}."


def _due_date(period: date) -> date:
    due = period + timedelta(days=_DUE_DAYS)
    while due.weekday() >= _SATURDAY or _is_presidents_day(due):
        due += timedelta(days=1)
    return due


def _is_presidents_day(day: date) -> bool:
    """The third Monday of February, the one federal holiday that can follow a 13F due date."""
    return day.month == 2 and day.weekday() == 0 and 15 <= day.day <= 21


def _no_latest_report(
    latest: LatestFilings, *, reported: date | None
) -> InstitutionalHoldingsResult:
    name = latest.company.name
    noticed = any(filing.form.startswith(_NOTICE) for filing in latest.filings)
    if latest.unread_until is not None:
        if reported is not None:
            held = (
                f"report quarters up to {quarter_name(reported)}, but an older filing can report "
                "a later quarter"
            )
        else:
            held = f"hold no 13F-HR{', only 13F-NT notices' if noticed else ''}"
        return _empty(
            latest.company,
            quarter=None,
            reason="not_searched",
            notes=[
                f"{name}'s filings back to {latest.unread_until.isoformat()} {held}; older ones "
                "were not read. Pass a quarter to read that quarter's."
            ],
        )
    note = (
        f"{name} files 13F-NT notices: its holdings are reported in another manager's 13F-HR."
        if noticed
        else _NOT_A_FILER.format(name=name)
    )
    return _empty(latest.company, quarter=None, reason="no_matching_filings", notes=[note])


def _empty(
    manager: CompanyRef, *, quarter: str | None, reason: str, notes: list[str]
) -> InstitutionalHoldingsResult:
    return InstitutionalHoldingsResult(
        manager=manager,
        quarter=quarter,
        filing=None,
        total_value_usd=None,
        positions_count=0,
        positions=[],
        next_cursor=None,
        reason=reason,
        notes=notes,
    )


_NOT_A_FILER = (
    "{name} has filed no 13F-HR. Only institutional managers with over $100 million in 13(f) "
    "securities, mostly US-listed stocks, file one; find_company finds a manager by name."
)


class Position(BaseModel):
    """One row of the 13F information table."""

    title: str = Field(
        description="The filing and the security, unique within the filing, e.g. `BERKSHIRE "
        "HATHAWAY INC 13F-HR 2026-Q3: APPLE INC COM (DFND, other managers 4,11)`."
    )
    issuer: str = Field(description="The issuer's name as the manager wrote it.")
    title_of_class: str = Field(description="The class of security, e.g. `COM`, `CL A`.")
    cusip: str = Field(description="The security's CUSIP.")
    value_usd: int = Field(description="Its market value at the quarter's end, in dollars.")
    shares: int | None = Field(description="The number of shares; null for a debt position.")
    principal_amount: int | None = Field(
        description="The principal amount of a debt position; null for shares."
    )
    put_call: str | None = Field(description="`PUT` or `CALL` for an option; else null.")
    discretion: str = Field(
        description="Investment discretion: `SOLE`, `DFND` (shared-defined), `OTR` (shared-other)."
    )
    other_managers: str | None = Field(
        description="The numbers of the other managers the row is reported for, e.g. `2,4`."
    )
    voting_sole: int = Field(description="Shares the manager votes alone.")
    voting_shared: int = Field(description="Shares it votes with others.")
    voting_none: int = Field(description="Shares it doesn't vote.")
    url: str = Field(description="The filing's index page on sec.gov.")


class InstitutionalHoldingsResult(BaseModel):
    manager: CompanyRef = Field(description="The institutional manager that filed the 13F.")
    quarter: str | None = Field(description="The quarter reported, e.g. `2026-Q3`.")
    filing: FilingRef | None = Field(
        description="The 13F-HR read, with its link; null when there is none."
    )
    total_value_usd: int | None = Field(
        description="The value of every position in the filing, in dollars."
    )
    positions_count: int = Field(description="How many rows the filing's information table has.")
    positions: list[Position] = Field(description="This page of positions, largest value first.")
    next_cursor: str | None = Field(
        description="Pass it as `cursor`, with the same manager and quarter, for the next "
        "positions; null after the last."
    )
    reason: str | None = Field(
        description="`no_matching_filings` when the manager filed no 13F-HR for the quarter, "
        "`not_searched` when its filings were too many to read them all (notes give the dates), "
        "`not_structured` for a filing without an XML information table; otherwise null."
    )
    notes: list[str] = Field(description="How to read the result, e.g. amendments not included.")
