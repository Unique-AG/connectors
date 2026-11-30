"""The SEC's company facts, one row per company, and the one row that keeps track of loading them.

- `company_facts` holds each company's JSON from the nightly companyfacts.zip, gzipped, with the
  date of its ZIP entry. A load writes a company only when that date changed, a chunk of rows
  per transaction, so a load that stops halfway keeps what it wrote.
- `company_facts_load` is one row in two halves. `attempt_*` is the latest attempt: when it
  started, when it finished, and its error. `loaded_*` and `companies_*` describe the load that
  produced the data now in `company_facts`: when it started, the file's Last-Modified, which
  answers give as `as_of`, and how many companies the file had and changed.

**One load at a time.** A process may load only once it has claimed the attempt: one
conditional UPDATE sets `attempt_started_at`, and only while `LoadDueRule` still says a load is
due. Two processes claiming at once queue on the row, and the second finds the first's start, so
it claims nothing. A claim holds no connection or lock. A process that dies leaves its start
behind, which keeps others from claiming until `no_attempt_since` passes it. An attempt records
its end only while `attempt_started_at` is still its own.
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
from edgar_mcp.persistence.models import CompanyFactsLoadRow
from edgar_mcp.persistence.models import CompanyFactsRow


class CompanyFactsEntry(BaseModel):
    """One company's facts as a load writes them."""

    cik: int
    entity_name: str
    zip_entry_date: datetime
    json_bytes: int
    # The JSON, gzipped.
    body: bytes


class CompanyFactsLoad(BaseModel):
    """The `company_facts_load` row: the latest attempt, and the load behind the current data."""

    attempt_started_at: AwareDatetime | None = None
    attempt_finished_at: AwareDatetime | None = None
    attempt_error: str | None = None
    loaded_at: AwareDatetime | None = None
    loaded_file_modified_at: AwareDatetime | None = None
    companies_in_file: int | None = None
    companies_changed: int | None = None


class LoadDueRule(BaseModel):
    """A load is due when none has loaded since `no_load_since`, and none was attempted after
    `no_attempt_since`.
    """

    no_load_since: AwareDatetime
    no_attempt_since: AwareDatetime

    def is_due(self, last_load: CompanyFactsLoad) -> bool:
        loaded = last_load.loaded_at is not None and last_load.loaded_at >= self.no_load_since
        attempted = (
            last_load.attempt_started_at is not None
            and last_load.attempt_started_at > self.no_attempt_since
        )
        return not loaded and not attempted


class CompletedLoad(BaseModel):
    """What a load that succeeded read and changed."""

    loaded_file_modified_at: AwareDatetime
    companies_in_file: int
    companies_changed: int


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

    async def bodies(self, ciks: list[int], /) -> dict[int, bytes]:
        """The gzipped JSON of each of `ciks` that is stored."""
        ...

    async def last_load(self) -> CompanyFactsLoad: ...

    async def claim_load(self, rule: LoadDueRule, /, *, started_at: datetime) -> bool:
        """Records an attempt started at `started_at` if a load is still due under `rule`, and
        says whether this call did. False means no load is due, or another process claimed it.
        """
        ...

    async def finish_load(self, completed: CompletedLoad, /, *, started_at: datetime) -> None:
        """Records the attempt started at `started_at` as the load behind the current data,
        unless its claim was lost.
        """
        ...

    async def fail_load(self, error: str, /, *, started_at: datetime) -> None:
        """Records the attempt started at `started_at` as failed with `error`, an error type,
        unless its claim was lost.
        """
        ...


# Each chunk is one statement run once per row, which asyncpg sends as one batch. A single
# INSERT with every row in VALUES costs many times the chunk's own size in memory.
_INSERT = insert(CompanyFactsRow).values(written_at=func.now())
_UPSERT = _INSERT.on_conflict_do_update(
    index_elements=[CompanyFactsRow.cik],
    set_={
        column: _INSERT.excluded[column]
        for column in ("entity_name", "zip_entry_date", "json_bytes", "body")
    }
    | {"written_at": func.now()},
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

    async def bodies(self, ciks: list[int], /) -> dict[int, bytes]:
        async with self._database() as session:
            rows = await session.execute(
                select(CompanyFactsRow.cik, CompanyFactsRow.body).where(
                    CompanyFactsRow.cik.in_(ciks)
                )
            )
            return {cik: body for cik, body in rows.tuples()}

    async def last_load(self) -> CompanyFactsLoad:
        async with self._database() as session:
            row = await session.get_one(CompanyFactsLoadRow, 1)
        return CompanyFactsLoad.model_validate(row, from_attributes=True)

    async def claim_load(self, rule: LoadDueRule, /, *, started_at: datetime) -> bool:
        load = CompanyFactsLoadRow
        async with self._database.begin() as session:
            claimed = await session.execute(
                update(load)
                .where(
                    load.id == 1,
                    or_(load.loaded_at.is_(None), load.loaded_at < rule.no_load_since),
                    or_(
                        load.attempt_started_at.is_(None),
                        load.attempt_started_at <= rule.no_attempt_since,
                    ),
                )
                .values(attempt_started_at=started_at, attempt_finished_at=None, attempt_error=None)
                .returning(load.id)
            )
            return claimed.first() is not None

    async def finish_load(self, completed: CompletedLoad, /, *, started_at: datetime) -> None:
        await self._end_attempt(
            started_at=started_at, values=completed.model_dump() | {"loaded_at": started_at}
        )

    async def fail_load(self, error: str, /, *, started_at: datetime) -> None:
        await self._end_attempt(started_at=started_at, values={"attempt_error": error})

    async def _end_attempt(self, *, started_at: datetime, values: Mapping[str, object]) -> None:
        load = CompanyFactsLoadRow
        async with self._database.begin() as session:
            await session.execute(
                update(load)
                .where(load.id == 1, load.attempt_started_at == started_at)
                .values(attempt_finished_at=func.now(), **values)
            )
