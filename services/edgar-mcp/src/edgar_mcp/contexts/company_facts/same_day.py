"""Companies that filed financial statements after the nightly companyfacts.zip, whose facts
are then read live from the SEC's API instead.

The SEC's feed of the latest filings is polled for 10-K, 10-Q, 20-F and 40-F filings, each with
its amendments. The list is held in memory: the server runs one replica, and a restart polls
again at once.
"""

import asyncio
from datetime import datetime
from datetime import timedelta
import logging

from edgar_mcp.contexts.company_facts.settings import CompanyFactsSettings
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import CURRENT_FILINGS_PAGE
from edgar_mcp.upstream import CurrentFiling
from edgar_mcp.upstream import CurrentFilingsPage
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

_logger = logging.getLogger(__name__)
# Each matches its amendments, and `10-K` a transition report's `10-KT`.
FINANCIAL_FORMS = ("10-K", "10-Q", "20-F", "40-F")
# The first poll reads back to its cutoff, at most this many pages a form: 2,000 filings, about
# four peak days of 10-Qs. Later polls read back to the newest filing the last one held.
_STARTUP_PAGES = 20
# The SEC compiles companyfacts.zip from filings processed some time before the file's
# Last-Modified: a filing accepted shortly before it may be missing from the file.
SAME_DAY_MARGIN = timedelta(hours=2)


class RecentFilers:
    """The 10-K, 10-Q, 20-F and 40-F filings and amendments the feed listed since a cutoff."""

    def __init__(self) -> None:
        self._filings: dict[int, list[CurrentFiling]] = {}
        # Per form, the newest filing the last poll read: the next poll reads back to it.
        self._newest: dict[str, datetime] = {}

    def filed_after(self, cik: int, moment: datetime) -> CurrentFiling | None:
        """The company's latest financial filing if EDGAR accepted it after `moment`."""
        filing = next(iter(self._filings.get(cik, [])), None)
        return filing if filing is not None and filing.accepted > moment else None

    async def poll(self, *, upstream: Upstream, since: datetime) -> None:
        """Adds the filings the feed lists from after `since` and drops those from before it."""
        read: list[CurrentFiling] = []
        newest = dict(self._newest)
        for form in FINANCIAL_FORMS:
            filings = await _read_back(upstream, form=form, since=since, to=self._newest.get(form))
            read += filings
            if filings:
                newest[form] = max(filing.accepted for filing in filings)
        kept = [filing for filings in self._filings.values() for filing in filings] + read
        unique = {filing.accession: filing for filing in kept if filing.accepted > since}
        by_company: dict[int, list[CurrentFiling]] = {}
        for filing in sorted(unique.values(), key=lambda filing: filing.accepted, reverse=True):
            by_company.setdefault(filing.cik, []).append(filing)
        self._filings = by_company
        self._newest = newest


async def _read_back(
    upstream: Upstream, *, form: str, since: datetime, to: datetime | None
) -> list[CurrentFiling]:
    """The feed's filings of `form`, newest first, back to `since` and to `to` when given."""
    filings: list[CurrentFiling] = []
    number = 0
    while to is not None or number < _STARTUP_PAGES:
        page = await _page(upstream, form=form, number=number)
        if page is None:
            break
        filings += page.filings
        oldest = min((filing.accepted for filing in page.filings), default=None)
        if page.entries < CURRENT_FILINGS_PAGE or (
            oldest is not None and (oldest <= since or (to is not None and oldest < to))
        ):
            break
        number += 1
    else:
        _logger.warning(
            "The first poll of the SEC's latest filings stopped at its page limit",
            extra={"form": form, "pages": _STARTUP_PAGES},
        )
    return filings


async def _page(upstream: Upstream, *, form: str, number: int) -> CurrentFilingsPage | None:
    """The feed's page `number` of `form`; None past its end, where the SEC answers no feed."""
    try:
        return (await upstream.current_filings(form, start=number * CURRENT_FILINGS_PAGE)).value
    except UpstreamError:
        if number == 0:
            raise
        return None


async def keep_recent_filers(
    recent: RecentFilers,
    *,
    upstream: Upstream,
    persistence: Persistence,
    settings: CompanyFactsSettings,
) -> None:
    """Polls the feed every `same_day_poll_seconds` until cancelled, for filings after the
    loaded companyfacts.zip. A failed poll is logged and keeps the last list: it runs in the
    server lifespan, where an error that escapes would stop the server.
    """
    while True:
        try:
            nightly = (await persistence.company_facts.last_load()).loaded_file_modified_at
            if nightly is not None:
                await recent.poll(upstream=upstream, since=nightly - SAME_DAY_MARGIN)
        except Exception:
            _logger.warning("Polling the SEC's feed of the latest filings failed", exc_info=True)
        await asyncio.sleep(settings.same_day_poll_seconds)
