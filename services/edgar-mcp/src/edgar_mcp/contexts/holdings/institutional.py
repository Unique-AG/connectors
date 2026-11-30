import asyncio
from datetime import date

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.filings import list_filings
from edgar_mcp.contexts.holdings.paging import decode_cursor
from edgar_mcp.contexts.holdings.paging import encode_cursor
from edgar_mcp.contexts.holdings.paging import quarter_end
from edgar_mcp.contexts.holdings.paging import quarter_name
from edgar_mcp.upstream import FilingIndex
from edgar_mcp.upstream import parse_cover
from edgar_mcp.upstream import parse_information_table
from edgar_mcp.upstream import ThirteenFHolding
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

# 13F filings since this day give values in dollars; earlier ones in thousands.
_DOLLARS_SINCE = date(2023, 1, 3)
# About 12 years of quarterly 13Fs and their amendments.
_FILINGS_READ = 50
_RESTATEMENT = "RESTATEMENT"


async def get_institutional_holdings(
    *,
    upstream: Upstream,
    manager: str,
    quarter: str | None,
    limit: int,
    cursor: str | None,
) -> InstitutionalHoldingsResult:
    """What `manager` reported holding on Form 13F-HR for `quarter`, the latest when None, largest
    positions first, `limit` at a time from `cursor`. A restatement replaces the quarter's
    report; an amendment that only adds holdings is named in `notes`.
    """
    period = quarter_end(quarter) if quarter else None
    listed = await list_filings(
        upstream=upstream,
        company=manager,
        forms=["13F-HR", "13F-NT"],
        since=period,
        # Amendments come within months; a window keeps an old quarter within the filings read.
        until=period.replace(year=period.year + 3) if period else None,
        cursor=None,
        limit=_FILINGS_READ,
    )
    reports = [filing for filing in listed.filings if filing.form.startswith("13F-HR")]
    reported = sorted({filing.period for filing in reports if filing.period}, reverse=True)
    noticed = sorted(
        {
            filing.period
            for filing in listed.filings
            if filing.form.startswith("13F-NT") and filing.period
        }
    )
    target = period or (reported[0] if reported else None)
    candidates = [filing for filing in reports if filing.period == target]
    if target is None or not candidates:
        return _no_report(listed.company, period=period, reported=reported, noticed=noticed)
    chosen, notes = await _report_for_quarter(upstream, candidates, cik=listed.company.cik)
    if period is None and (later := [day for day in noticed if day > target]):
        notes.append(
            f"Since {quarter_name(later[0])}, {listed.company.name} files 13F-NT notices: its "
            "holdings are reported in another manager's 13F-HR, so this is its latest own report."
        )
    index = (await upstream.filing_index(listed.company.cik, chosen.accession)).value
    table = _information_table(index)
    if table is None:
        return InstitutionalHoldingsResult(
            manager=listed.company,
            quarter=quarter_name(target),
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
    raw = await upstream.document(listed.company.cik, chosen.accession, table)
    try:
        rows = await asyncio.to_thread(parse_information_table, raw.body)
    except ValueError as error:
        raise UpstreamError(
            "Unexpected answer from the SEC: not a 13F information table"
        ) from error
    scale = 1 if chosen.filed >= _DOLLARS_SINCE else 1000
    if scale != 1:
        notes.append("This 13F reported values in thousands of dollars; they are shown in dollars.")
    positions = sorted(
        (_position(row, scale=scale) for row in rows), key=lambda row: -row.value_usd
    )
    offset = decode_cursor(cursor, accession=chosen.accession) if cursor else 0
    page = positions[offset : offset + limit]
    end = offset + len(page)
    notes.append(
        "Each position is a row of the filing: the same security can appear in several rows, "
        "split by investment discretion or by the other managers it is reported for."
    )
    return InstitutionalHoldingsResult(
        manager=listed.company,
        quarter=quarter_name(target),
        filing=chosen,
        total_value_usd=sum(position.value_usd for position in positions),
        positions_count=len(positions),
        positions=page,
        next_cursor=encode_cursor(chosen.accession, offset=end) if end < len(positions) else None,
        reason=None,
        notes=notes,
    )


async def _report_for_quarter(
    upstream: Upstream, candidates: list[FilingRef], *, cik: int
) -> tuple[FilingRef, list[str]]:
    """The newest restatement of the quarter, else its original report, else its newest
    amendment; and notes naming each later amendment that only added holdings. `candidates` are
    newest first.
    """
    adding: list[FilingRef] = []
    for filing in candidates:
        if not filing.form.endswith("/A") or await _restates(upstream, filing, cik=cik):
            break
        adding.append(filing)
    else:
        filing, adding = adding[0], adding[1:]
    notes = [
        f"The amendment {amendment.accession}, filed {amendment.filed.isoformat()}, adds "
        "holdings to this quarter's report and is not included: read it with get_filing."
        for amendment in adding
    ]
    return filing, notes


async def _restates(upstream: Upstream, amendment: FilingRef, *, cik: int) -> bool:
    index = (await upstream.filing_index(cik, amendment.accession)).value
    primary = _primary_document(index)
    if primary is None:
        return False
    body = (await upstream.document(cik, amendment.accession, primary)).body
    try:
        return parse_cover(body).amendment_type == _RESTATEMENT
    except ValueError:
        return False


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


def _position(row: ThirteenFHolding, *, scale: int) -> Position:
    return Position(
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
    )


def _no_report(
    manager: CompanyRef, *, period: date | None, reported: list[date], noticed: list[date]
) -> InstitutionalHoldingsResult:
    if period in noticed or (period is None and noticed):
        note = (
            f"{manager.name} filed a 13F-NT notice{' for that quarter' if period else ''}: its "
            "holdings are reported in another manager's 13F-HR."
        )
    elif reported:
        latest = ", ".join(quarter_name(day) for day in reported[:4])
        note = f"{manager.name} filed no 13F-HR for that quarter. Its latest: {latest}."
    else:
        note = (
            f"{manager.name} has filed no 13F-HR"
            f"{' since that quarter' if period else ''}. Only institutional managers with over "
            "$100 million in US equities file one; find_company finds a manager by name."
        )
    return InstitutionalHoldingsResult(
        manager=manager,
        quarter=quarter_name(period) if period else None,
        filing=None,
        total_value_usd=None,
        positions_count=0,
        positions=[],
        next_cursor=None,
        reason="no_matching_filings",
        notes=[note],
    )


class Position(BaseModel):
    """One row of the 13F information table."""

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
        description="Investment discretion: `SOLE`, `DFND` (shared-defined) or `OTR` (other)."
    )
    other_managers: str | None = Field(
        description="The numbers of the other managers the row is reported for, e.g. `2,4`."
    )
    voting_sole: int = Field(description="Shares the manager votes alone.")
    voting_shared: int = Field(description="Shares it votes with others.")
    voting_none: int = Field(description="Shares it doesn't vote.")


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
        "`not_structured` for a filing without an XML information table; otherwise null."
    )
    notes: list[str] = Field(description="How to read the result, e.g. amendments not included.")
