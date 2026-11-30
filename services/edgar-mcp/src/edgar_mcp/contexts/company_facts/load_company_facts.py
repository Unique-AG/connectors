"""Keeps `company_facts` loaded from the SEC's companyfacts.zip, which it recompiles nightly.

**When.** Every process checks at startup and every `check_every_seconds`. A load is due when
none has loaded since the last `load_after` New York time, after the SEC's recompile, and none
was attempted in the last `retry_after_seconds`. That spaces out the retries of a failing load,
and covers a process that died mid-load.

**Who.** The process that claims the attempt in `company_facts_load`, with one conditional
UPDATE (the `persistence` docstring explains it). Of several processes that find a load due, one
loads. An attempt is cut off after `retry_after_seconds`, so no other process claims one while it
runs.

**What.** The file is downloaded to `download_dir`, or `zip_path` is read in its place for local
development. The ZIP's directory is walked entry by entry, and each company whose entry date
differs from the stored one is read and written, a chunk of about `_CHUNK_BYTES` at a time, a
transaction per chunk. Nothing but the directory and one chunk is in memory at once. Then the
download is deleted, and the load recorded with the file's Last-Modified and the companies the
file had and changed.

**Failure.** An error is recorded by its type, and the load is due again `retry_after_seconds`
after the attempt started. Chunks already written stay, and the next load skips them. An attempt
cancelled at shutdown records nothing: its `attempt_finished_at` stays empty, which reads as
stopped.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from datetime import timedelta
from datetime import UTC
import logging
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime
from pydantic import BaseModel

from edgar_mcp.contexts.company_facts.companyfacts_zip import CompanyFactsZip
from edgar_mcp.contexts.company_facts.settings import CompanyFactsSettings
from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import CompletedLoad
from edgar_mcp.persistence import LoadDueRule
from edgar_mcp.persistence import Persistence
from edgar_mcp.telemetry import COMPANY_FACTS_LOADED
from edgar_mcp.upstream import Upstream

_logger = logging.getLogger(__name__)
_NEW_YORK = ZoneInfo("America/New_York")
# About 200 companies at the median entry of 37 KB. Measured on the real file, a first load of
# every company peaks under 300 MB with chunks of this size.
_CHUNK_BYTES = 8 << 20


async def keep_company_facts_loaded(
    *, upstream: Upstream, persistence: Persistence, settings: CompanyFactsSettings
) -> None:
    """Loads companyfacts.zip whenever a load is due, until cancelled. A failed load is logged
    and tried again later: it runs in the server lifespan, where an error that escapes would stop
    the server.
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
) -> CompletedLoad | None:
    """Loads companyfacts.zip if a load is due at `now` and this process claims it. None when it
    did not load.
    """
    store = persistence.company_facts
    last_load = await store.last_load()
    _report_loaded_at(last_load)
    rule = _due_rule(now, settings=settings)
    if rule is None or not rule.is_due(last_load):
        return None
    if not await store.claim_load(rule, started_at=now):
        return None
    try:
        async with asyncio.timeout(settings.retry_after_seconds):
            completed = await _load(upstream=upstream, persistence=persistence, settings=settings)
    except Exception as error:
        await store.fail_load(type(error).__name__, started_at=now)
        raise
    await store.finish_load(completed, started_at=now)
    _report_loaded_at(await store.last_load())
    _logger.info(
        "Loaded the SEC's companyfacts.zip",
        extra={"in_file": completed.companies_in_file, "changed": completed.companies_changed},
    )
    return completed


def _due_rule(now: datetime, *, settings: CompanyFactsSettings) -> LoadDueRule | None:
    """When a load is due at `now`, or None while loading is off."""
    if not settings.load_enabled:
        return None
    local = now.astimezone(_NEW_YORK)
    last_recompile = datetime.combine(local.date(), settings.load_after, _NEW_YORK)
    if last_recompile > local:
        last_recompile -= timedelta(days=1)
    return LoadDueRule(
        no_load_since=last_recompile,
        no_attempt_since=now - timedelta(seconds=settings.retry_after_seconds),
    )


async def _load(
    *, upstream: Upstream, persistence: Persistence, settings: CompanyFactsSettings
) -> CompletedLoad:
    store = persistence.company_facts
    async with _companyfacts_file(upstream=upstream, settings=settings) as source:
        stored_dates = await store.entry_dates()
        with source.path.open("rb") as file:
            archive = await asyncio.to_thread(CompanyFactsZip, file)
            changed = (
                entry
                for entry in archive.entries()
                if stored_dates.get(entry.cik) != entry.entry_date
            )
            chunks = archive.read_chunks(changed, max_bytes=_CHUNK_BYTES)
            companies_changed = 0
            while chunk := await asyncio.to_thread(next, chunks, None):
                await store.upsert(chunk)
                companies_changed += len(chunk)
            companies_in_file = archive.entry_count()
    return CompletedLoad(
        loaded_file_modified_at=source.last_modified,
        companies_in_file=companies_in_file,
        companies_changed=companies_changed,
    )


@asynccontextmanager
async def _companyfacts_file(
    *, upstream: Upstream, settings: CompanyFactsSettings
) -> AsyncGenerator[CompanyFactsFile]:
    """The file to load: the one `zip_path` names, kept, or a download, deleted afterwards
    however the load ends.
    """
    if settings.zip_path is not None:
        modified = datetime.fromtimestamp(settings.zip_path.stat().st_mtime, UTC)
        yield CompanyFactsFile(path=settings.zip_path, last_modified=modified)
        return
    path = settings.download_dir / "companyfacts.zip"
    try:
        last_modified = await upstream.download_companyfacts(path)
        yield CompanyFactsFile(path=path, last_modified=last_modified)
    finally:
        path.unlink(missing_ok=True)


def _report_loaded_at(last_load: CompanyFactsLoad) -> None:
    if last_load.loaded_at is not None:
        COMPANY_FACTS_LOADED.set(last_load.loaded_at.timestamp())


class CompanyFactsFile(BaseModel):
    """A companyfacts.zip on disk, and when the SEC last changed it."""

    path: Path
    last_modified: AwareDatetime
