"""How the holdings tools find a filer's report for a period; the README has the rules."""

from collections.abc import Callable
from datetime import date
from datetime import timedelta

from pydantic import BaseModel

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.filings import cursor_filed
from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.filings import list_filings
from edgar_mcp.upstream import Upstream

# list_filings calls per read, each of at most 3 older submissions pages: a bank's are about
# 370 kB each (JPMorgan's), so about 2 MB.
_CALLS = 2
_LISTED = 50
# The latest report is among the newest few filings of its forms.
_LATEST_LISTED = 4


class PeriodFilings(BaseModel):
    company: CompanyRef
    # The period's last day.
    period: date
    # The period's filings read, newest first.
    filings: list[FilingRef]
    # The first day of the window read first, and of the periods kept.
    window_from: date
    # The last day of the window the period's report is due in, read first.
    due_by: date
    # Set when the window was not read to its start: filings filed from the period's end to
    # this day were not read.
    window_unread_until: date | None
    # Set when the later filings were not all read: those filed after `due_by` up to this day
    # were not read.
    later_unread_until: date | None

    def unread_notes(self, form: str) -> list[str]:
        """What was not read, for a result's notes; `form` is the report's, e.g. `13F-HR`."""
        notes: list[str] = []
        if self.window_unread_until is not None:
            notes.append(
                f"{self.company.name} files so many filings that those filed from "
                f"{self.window_from.isoformat()} to "
                f"{self.window_unread_until.isoformat()}, when this period's {form} was due, were "
                f"not all read in this call. list_filings with forms `{form}` and these dates "
                "lists them."
            )
        if self.later_unread_until is not None:
            start = self.due_by + timedelta(days=1)
            notes.append(
                f"Later amendments were read back to {self.later_unread_until.isoformat()}: one "
                f"filed from {start.isoformat()} to {self.later_unread_until.isoformat()} is not "
                f"included. list_filings with forms `{form}` and these dates lists them."
            )
        return notes


class LatestFilings(BaseModel):
    company: CompanyRef
    # Every filing of the forms read, newest first.
    filings: list[FilingRef]
    # Set when older filings were not read: those filed on or before this day.
    unread_until: date | None


async def find_period_filings(
    *,
    upstream: Upstream,
    company: str,
    forms: list[str],
    period: date,
    due_within: timedelta,
    period_from: date | None = None,
) -> PeriodFilings:
    """The filings of `forms` for `period`: its due window first, then later amendments. With
    `period_from`, a filing's period may be any day from it to `period`, as a fund's fiscal
    quarter ends in any month of a calendar quarter.
    """
    window_from = period_from or period
    due_by = period + due_within
    window = await _read(upstream, company=company, forms=forms, since=window_from, until=due_by)
    filings = window.filings
    later_unread_until = None
    if window.unread_until is None:
        later = await _read(
            upstream,
            company=str(window.company.cik),
            forms=forms,
            since=due_by + timedelta(days=1),
            until=None,
        )
        filings = later.filings + filings
        later_unread_until = later.unread_until
    return PeriodFilings(
        company=window.company,
        period=period,
        filings=[
            filing
            for filing in filings
            if filing.period is not None and window_from <= filing.period <= period
        ],
        window_from=window_from,
        due_by=due_by,
        window_unread_until=window.unread_until,
        later_unread_until=later_unread_until,
    )


async def find_latest_filings(
    *,
    upstream: Upstream,
    company: str,
    forms: list[str],
    enough: Callable[[list[FilingRef]], bool],
    listed: int = _LATEST_LISTED,
) -> LatestFilings:
    """The newest filings of `forms`, `listed` a call, read until `enough` holds of them."""
    found = await _read(
        upstream,
        company=company,
        forms=forms,
        since=None,
        until=None,
        limit=listed,
        enough=enough,
    )
    return LatestFilings(
        company=found.company, filings=found.filings, unread_until=found.unread_until
    )


class _Read(BaseModel):
    company: CompanyRef
    filings: list[FilingRef]
    unread_until: date | None


async def _read(
    upstream: Upstream,
    *,
    company: str,
    forms: list[str],
    since: date | None,
    until: date | None,
    limit: int = _LISTED,
    enough: Callable[[list[FilingRef]], bool] = lambda _: False,
) -> _Read:
    # After the first call, by CIK: a ticker is not looked up again.
    asked = company
    cursor: str | None = None
    filings: list[FilingRef] = []
    calls = 0
    while True:
        listed = await list_filings(
            upstream=upstream,
            company=asked,
            forms=forms,
            since=since,
            until=until,
            cursor=cursor,
            limit=limit,
        )
        calls += 1
        asked = str(listed.company.cik)
        filings.extend(listed.filings)
        cursor = listed.next_cursor
        if cursor is None or enough(filings) or calls == _CALLS:
            return _Read(
                company=listed.company,
                filings=filings,
                unread_until=cursor_filed(cursor) if cursor else None,
            )
