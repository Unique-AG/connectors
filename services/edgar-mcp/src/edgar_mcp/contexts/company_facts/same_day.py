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
# The feed spans about three business days; in the busiest weeks a form fills a few pages.
_MAX_PAGES = 5
# The SEC compiles companyfacts.zip from filings processed some time before the file's
# Last-Modified: a filing accepted shortly before it may be missing from the file.
SAME_DAY_MARGIN = timedelta(hours=2)


class RecentFilers:
    """The latest 10-K, 10-Q, 20-F or 40-F of each company that filed one after a given time."""

    def __init__(self) -> None:
        self._latest: dict[int, CurrentFiling] = {}

    def filed_after(self, cik: int, moment: datetime) -> CurrentFiling | None:
        """The company's latest financial filing if EDGAR accepted it after `moment`."""
        filing = self._latest.get(cik)
        return filing if filing is not None and filing.accepted > moment else None

    async def poll(self, *, upstream: Upstream, since: datetime) -> None:
        """Replaces the list with the filings the SEC's feed holds from after `since`."""
        latest: dict[int, CurrentFiling] = {}
        for form in FINANCIAL_FORMS:
            for number in range(_MAX_PAGES):
                page = await _page(upstream, form=form, number=number)
                if page is None:
                    break
                for filing in page.filings:
                    known = latest.get(filing.cik)
                    if filing.accepted > since and (
                        known is None or filing.accepted > known.accepted
                    ):
                        latest[filing.cik] = filing
                oldest = min((filing.accepted for filing in page.filings), default=None)
                if page.entries < CURRENT_FILINGS_PAGE or (oldest and oldest <= since):
                    break
        self._latest = latest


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
