"""The SEC's company facts, one row per company, and the bookkeeping of the loads that write them.

- `company_facts` holds each company's JSON from the nightly companyfacts.zip, gzipped, with the
  date of its ZIP entry. A load writes a company only when that date changed, a chunk of rows
  per transaction, so a load that stops halfway keeps what it wrote.
- `bulk_load_state` holds one row per bulk file: the last load started, the last that
  succeeded, and the file's Last-Modified, which answers give as `as_of`.

**One load at a time.** A process may load only once it has claimed the state row: one
conditional UPDATE sets `started_at`, and only while a load is still due under `LoadDue`. Two
processes claiming at once queue on the row, and the second finds the first's `started_at`, so it
claims nothing. A claim holds no connection or lock, and a process that dies leaves
`started_at` behind, which keeps others from starting until `LoadDue.last_start_before` passes
it. A load records its end only while `started_at` is still its own.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol, runtime_checkable

from pydantic import AwareDatetime
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert

from edgar_mcp.persistence.database import Database
from edgar_mcp.persistence.models import BulkLoadStateRow
from edgar_mcp.persistence.models import CompanyFactsRow

_SOURCE = "companyfacts"


class CompanyFactsEntry(BaseModel):
    """One company's facts as a load writes them."""

    cik: int
    entity_name: str
    zip_entry_date: datetime
    json_bytes: int
    # The JSON, gzipped.
    body: bytes


class BulkLoadState(BaseModel):
    """The last load of a bulk file, and the last that succeeded."""

    last_modified: AwareDatetime | None = None
    started_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None
    succeeded_at: AwareDatetime | None = None
    companies_seen: int | None = None
    companies_written: int | None = None
    error: str | None = None


class LoadDue(BaseModel):
    """When a load is due: the last success started before `last_success_before`, and the last
    load, failed or unfinished, started at or before `last_start_before`.
    """

    last_success_before: AwareDatetime
    last_start_before: AwareDatetime

    def holds_for(self, state: BulkLoadState) -> bool:
        succeeded = (
            state.succeeded_at is not None and state.succeeded_at >= self.last_success_before
        )
        started = state.started_at is not None and state.started_at > self.last_start_before
        return not succeeded and not started


class LoadResult(BaseModel):
    """What a load that succeeded read and wrote."""

    last_modified: AwareDatetime
    companies_seen: int
    companies_written: int


@runtime_checkable
class CompanyFactsStore(Protocol):
    async def entry_dates(self) -> dict[int, datetime]:
        """Every stored company's ZIP entry date, so a load skips the unchanged ones. About
        20,000 small pairs; never the bodies.
        """
        ...

    async def upsert(self, entries: list[CompanyFactsEntry], /) -> None:
        """Writes one chunk of entries in one transaction, stamped with the time of the write.
        The caller keeps a chunk small: its bodies are all in memory at once.
        """
        ...

    async def load_state(self) -> BulkLoadState:
        """The state of the companyfacts loads, empty before the first."""
        ...

    async def claim_load(self, due: LoadDue, /, *, started_at: datetime) -> bool:
        """Records a load started at `started_at` if one is still due, and says whether this
        call did. False means no load is due, or another process claimed it first.
        """
        ...

    async def record_success(self, result: LoadResult, /, *, started_at: datetime) -> None:
        """Records the load claimed at `started_at` as succeeded, unless its claim was lost."""
        ...

    async def record_failure(self, error: str, /, *, started_at: datetime) -> None:
        """Records the load claimed at `started_at` as failed with `error`, an error type,
        unless its claim was lost.
        """
        ...


# Each chunk is one statement run once per row, which asyncpg sends as one batch. A single
# INSERT with every row in VALUES costs many times the chunk's own size in memory.
_INSERT = insert(CompanyFactsRow).values(processed_at=func.now())
_UPSERT = _INSERT.on_conflict_do_update(
    index_elements=[CompanyFactsRow.cik],
    set_={
        column: _INSERT.excluded[column]
        for column in ("entity_name", "zip_entry_date", "json_bytes", "body")
    }
    | {"processed_at": func.now()},
)


class PostgresCompanyFactsStore:
    def __init__(self, database: Database) -> None:
        self._database: Database = database

    async def entry_dates(self) -> dict[int, datetime]:
        async with self._database() as session:
            rows = await session.execute(
                select(CompanyFactsRow.cik, CompanyFactsRow.zip_entry_date)
            )
            return {cik: date for cik, date in rows}

    async def upsert(self, entries: list[CompanyFactsEntry], /) -> None:
        if not entries:
            return
        async with self._database.begin() as session:
            await session.execute(_UPSERT, [entry.model_dump() for entry in entries])

    async def load_state(self) -> BulkLoadState:
        async with self._database() as session:
            row = await session.get(BulkLoadStateRow, _SOURCE)
        if row is None:
            return BulkLoadState()
        return BulkLoadState.model_validate(row, from_attributes=True)

    async def claim_load(self, due: LoadDue, /, *, started_at: datetime) -> bool:
        state = BulkLoadStateRow
        async with self._database.begin() as session:
            await session.execute(insert(state).values(source=_SOURCE).on_conflict_do_nothing())
            claimed = await session.execute(
                update(state)
                .where(
                    state.source == _SOURCE,
                    or_(
                        state.succeeded_at.is_(None),
                        state.succeeded_at < due.last_success_before,
                    ),
                    or_(state.started_at.is_(None), state.started_at <= due.last_start_before),
                )
                .values(started_at=started_at, finished_at=None, error=None)
                .returning(state.source)
            )
            return claimed.first() is not None

    async def record_success(self, result: LoadResult, /, *, started_at: datetime) -> None:
        await self._record_end(
            started_at=started_at,
            values=result.model_dump() | {"succeeded_at": started_at, "error": None},
        )

    async def record_failure(self, error: str, /, *, started_at: datetime) -> None:
        await self._record_end(started_at=started_at, values={"error": error})

    async def _record_end(self, *, started_at: datetime, values: Mapping[str, object]) -> None:
        state = BulkLoadStateRow
        async with self._database.begin() as session:
            await session.execute(
                update(state)
                .where(state.source == _SOURCE, state.started_at == started_at)
                .values(finished_at=func.now(), **values)
            )
