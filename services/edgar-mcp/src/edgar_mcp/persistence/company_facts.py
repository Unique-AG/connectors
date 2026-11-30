"""The SEC's company facts, one row per company, loaded from the nightly companyfacts.zip, and
the bookkeeping of those loads.
"""

from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Protocol, runtime_checkable

from pydantic import AwareDatetime
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from edgar_mcp.persistence.database import Database
from edgar_mcp.persistence.models import BulkLoadStateRow
from edgar_mcp.persistence.models import CompanyFactsRow

COMPANY_FACTS_SOURCE = "companyfacts"
# Any fixed number, the same in every process: pg_try_advisory_lock takes a bigint key.
_LOAD_LOCK_KEY = 0x45_44_47_41_52_43_46  # "EDGARCF"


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


@runtime_checkable
class CompanyFactsStore(Protocol):
    async def entry_dates(self) -> dict[int, datetime]:
        """Every stored company's ZIP entry date, so a load skips the unchanged ones."""
        ...

    async def upsert(self, entries: list[CompanyFactsEntry], /) -> None:
        """Writes `entries` in one transaction, stamped with the time of the write."""
        ...

    async def load_state(self) -> BulkLoadState:
        """The state of the companyfacts loads, empty before the first."""
        ...

    async def record_load(self, state: BulkLoadState, /) -> None: ...

    def hold_load_lock(self) -> AbstractAsyncContextManager[bool]:
        """Whether this process holds the lock only one load at a time may hold, kept while the
        context is open. It does not wait: False means another process is loading.
        """
        ...


class PostgresCompanyFactsStore:
    def __init__(self, database: Database) -> None:
        self._database: Database = database

    async def entry_dates(self) -> dict[int, datetime]:
        async with self._database() as session:
            rows = await session.execute(
                select(CompanyFactsRow.cik, CompanyFactsRow.zip_entry_date)
            )
            return {cik: date for cik, date in rows.tuples()}

    async def upsert(self, entries: list[CompanyFactsEntry], /) -> None:
        if not entries:
            return
        rows = insert(CompanyFactsRow).values(
            [entry.model_dump() | {"processed_at": func.now()} for entry in entries]
        )
        upsert = rows.on_conflict_do_update(
            index_elements=[CompanyFactsRow.cik],
            set_={
                column: rows.excluded[column]
                for column in ("entity_name", "zip_entry_date", "json_bytes", "body")
            }
            | {"processed_at": func.now()},
        )
        async with self._database.begin() as session:
            await session.execute(upsert)

    async def load_state(self) -> BulkLoadState:
        async with self._database() as session:
            row = await session.get(BulkLoadStateRow, COMPANY_FACTS_SOURCE)
        if row is None:
            return BulkLoadState()
        return BulkLoadState.model_validate(row, from_attributes=True)

    async def record_load(self, state: BulkLoadState, /) -> None:
        values = state.model_dump()
        row = insert(BulkLoadStateRow).values(source=COMPANY_FACTS_SOURCE, **values)
        async with self._database.begin() as session:
            await session.execute(
                row.on_conflict_do_update(index_elements=[BulkLoadStateRow.source], set_=values)
            )

    @asynccontextmanager
    async def hold_load_lock(self) -> AsyncGenerator[bool]:
        """A session-level advisory lock on a connection of its own, which this context keeps.
        Postgres frees it if the connection dies, so a crashed pod never keeps it. The connection
        autocommits, so it holds no transaction open for the minutes a load takes.
        """
        async with self._database() as session:
            connection = await session.connection(
                execution_options={"isolation_level": "AUTOCOMMIT"}
            )
            locked = bool(
                await connection.scalar(select(func.pg_try_advisory_lock(_LOAD_LOCK_KEY)))
            )
            try:
                yield locked
            finally:
                if locked:
                    await connection.scalar(select(func.pg_advisory_unlock(_LOAD_LOCK_KEY)))
