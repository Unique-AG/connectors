"""Companies that filed financial statements lately, from the SEC's feed of the latest filings."""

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
# A filing from before the nightly file may be missing from it, as one filed after hours or one
# the SEC hasn't added at all: each is kept about as long as the feed lists it.
_KEPT_BEFORE_NIGHTLY = timedelta(days=3)


class RecentFilers:
    """The 10-K, 10-Q, 20-F and 40-F filings and amendments the feed listed since a cutoff."""

    def __init__(self) -> None:
        self._filings: dict[int, list[CurrentFiling]] = {}
        # Per form, the newest filing the last poll read: the next poll reads back to it.
        self._newest: dict[str, datetime] = {}

    def filings(self, cik: int) -> list[CurrentFiling]:
        """The company's filings, newest first."""
        return self._filings.get(cik, [])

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
        # The oldest entry of any form: a page may hold none of `form`, as when the SEC ignored it.
        if (
            page.entries < CURRENT_FILINGS_PAGE
            or page.oldest is None
            or page.oldest <= since
            or (to is not None and page.oldest <= to)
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
    """Polls until cancelled; a failed poll is logged, as an error that escapes stops the server."""
    while True:
        try:
            nightly = (await persistence.company_facts.last_load()).loaded_file_modified_at
            if nightly is not None:
                await recent.poll(upstream=upstream, since=nightly - _KEPT_BEFORE_NIGHTLY)
        except Exception:
            _logger.warning("Polling the SEC's feed of the latest filings failed", exc_info=True)
        await asyncio.sleep(settings.same_day_poll_seconds)
