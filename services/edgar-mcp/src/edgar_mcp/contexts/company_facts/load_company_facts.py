import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from datetime import timedelta
from datetime import UTC
from itertools import batched
import logging
from pathlib import Path
import zipfile
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from edgar_mcp.contexts.company_facts.settings import CompanyFactsSettings
from edgar_mcp.contexts.company_facts.zip_entries import company_entries
from edgar_mcp.contexts.company_facts.zip_entries import entry_date
from edgar_mcp.contexts.company_facts.zip_entries import read_entries
from edgar_mcp.persistence import BulkLoadState
from edgar_mcp.persistence import Persistence
from edgar_mcp.telemetry import COMPANY_FACTS_LOADED
from edgar_mcp.upstream import Upstream

_logger = logging.getLogger(__name__)
_NEW_YORK = ZoneInfo("America/New_York")
# About 7 MB of gzipped JSON at the median entry, written in one transaction.
_ENTRIES_PER_WRITE = 200


async def keep_company_facts_loaded(
    *, upstream: Upstream, persistence: Persistence, settings: CompanyFactsSettings
) -> None:
    """Loads companyfacts.zip whenever a load is due, checking every `check_every_seconds`
    until cancelled. A failed load is logged and recorded, and tried again later: it runs in the
    server lifespan, where an error that escapes would stop the server.
    """
    while True:
        try:
            await load_company_facts_when_due(
                upstream=upstream, persistence=persistence, settings=settings, now=datetime.now(UTC)
            )
        except Exception:
            _logger.warning("The load of the SEC's companyfacts.zip failed", exc_info=True)
        await asyncio.sleep(settings.check_every_seconds)


async def load_company_facts_when_due(
    *, upstream: Upstream, persistence: Persistence, settings: CompanyFactsSettings, now: datetime
) -> LoadOutcome | None:
    """Loads companyfacts.zip into `company_facts` when no load has succeeded since the SEC's
    last nightly recompile, writing only the companies whose entry changed. None when no load
    was due, or another process holds the load. One process loads at a time.
    """
    store = persistence.company_facts
    state = await store.load_state()
    _report_age(state)
    if not _due(state, now=now, settings=settings):
        return None
    async with store.hold_load_lock() as locked:
        if not locked:
            return None
        # Another process may have loaded while this one waited for the lock.
        state = await store.load_state()
        if not _due(state, now=now, settings=settings):
            return None
        started = state.model_copy(update={"started_at": now, "finished_at": None, "error": None})
        await store.record_load(started)
        try:
            outcome = await _load(upstream=upstream, persistence=persistence, settings=settings)
        except BaseException as error:
            failed = started.model_copy(
                update={"finished_at": datetime.now(UTC), "error": type(error).__name__}
            )
            await asyncio.shield(store.record_load(failed))
            raise
        succeeded = started.model_copy(
            update={
                "last_modified": outcome.last_modified,
                "finished_at": datetime.now(UTC),
                # When it started, not finished: it read a file the SEC wrote before then.
                "succeeded_at": now,
                "companies_seen": outcome.companies_seen,
                "companies_written": outcome.companies_written,
            }
        )
        await store.record_load(succeeded)
    _report_age(succeeded)
    _logger.info(
        "Loaded the SEC's companyfacts.zip",
        extra={"seen": outcome.companies_seen, "written": outcome.companies_written},
    )
    return outcome


async def _load(
    *, upstream: Upstream, persistence: Persistence, settings: CompanyFactsSettings
) -> LoadOutcome:
    async with _zip_file(upstream=upstream, settings=settings) as (path, last_modified):
        stored = await persistence.company_facts.entry_dates()
        with zipfile.ZipFile(path) as archive, path.open("rb") as file:
            entries = company_entries(archive)
            changed = [
                (cik, info)
                for cik, info in sorted(entries.items())
                if stored.get(cik) != entry_date(info)
            ]
            for batch in batched(changed, _ENTRIES_PER_WRITE, strict=False):
                rows = await asyncio.to_thread(read_entries, file, list(batch))
                await persistence.company_facts.upsert(rows)
    return LoadOutcome(
        last_modified=last_modified, companies_seen=len(entries), companies_written=len(changed)
    )


@asynccontextmanager
async def _zip_file(
    *, upstream: Upstream, settings: CompanyFactsSettings
) -> AsyncGenerator[tuple[Path, datetime]]:
    """The file to load and its date: the one `zip_path` names, kept, or a download, deleted
    once loaded.
    """
    if settings.zip_path is not None:
        modified = datetime.fromtimestamp(settings.zip_path.stat().st_mtime, UTC)
        yield settings.zip_path, modified
        return
    path = settings.download_dir / "companyfacts.zip"
    try:
        yield path, await upstream.download_companyfacts(path)
    finally:
        path.unlink(missing_ok=True)


def _due(state: BulkLoadState, *, now: datetime, settings: CompanyFactsSettings) -> bool:
    """Due when no load succeeded since the last `load_after` in New York, and none was tried in
    the last `retry_after_seconds`, which spaces out the retries of a failing load.
    """
    if not settings.load_enabled:
        return False
    local = now.astimezone(_NEW_YORK)
    cutoff = datetime.combine(local.date(), settings.load_after, _NEW_YORK)
    if cutoff > local:
        cutoff -= timedelta(days=1)
    if state.succeeded_at is not None and state.succeeded_at >= cutoff:
        return False
    retry_after = timedelta(seconds=settings.retry_after_seconds)
    return state.started_at is None or state.started_at <= now - retry_after


def _report_age(state: BulkLoadState) -> None:
    if state.succeeded_at is not None:
        COMPANY_FACTS_LOADED.set(state.succeeded_at.timestamp())


class LoadOutcome(BaseModel):
    last_modified: datetime
    companies_seen: int
    companies_written: int
