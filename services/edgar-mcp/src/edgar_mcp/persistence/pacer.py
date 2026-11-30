"""The SEC limiter every process of a deployment shares, kept in Postgres.

The SEC allows a company 10 requests a second across all its machines, and blocks it for about
10 minutes when it goes over. So a request is only sent during a *turn*, and a turn is two rows
written in one transaction:

- A **slot** in `sec_pacer`: the moment the request may start. Slots are handed out
  `1 / requests_per_second` apart from `next_slot`, which spaces the starts the way the SEC
  measures them, and never before `paused_until`, which is set after the SEC throttled us.
- A **lease** in `sec_request_leases`: proof the turn is out. At most `max_concurrent_requests`
  exist, and a turn still waiting for its slot counts. A process that dies keeps its leases until
  they expire, `lease_seconds` after their slot; the next turn taken deletes them. A download
  that streams for minutes takes a longer lease and renews it while data arrives, so a live
  download never expires and a dead one does.

Every turn locks the one `sec_pacer` row (`FOR UPDATE`) for the millisecond it takes to read and
move `next_slot`, so two processes never get the same slot. Every time is the database's, so pods
whose clocks disagree still space their requests correctly.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from datetime import timedelta
import logging
import socket
from typing import ClassVar
import uuid

from mcp_configs import shared_config
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict
from sqlalchemy import DateTime
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy import type_coerce
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from edgar_mcp.persistence.database import Database
from edgar_mcp.persistence.models import SecPacerRow
from edgar_mcp.persistence.models import SecRequestLeaseRow
from edgar_mcp.shared import Lease
from edgar_mcp.shared import SecBusyError

_logger = logging.getLogger(__name__)
_POLL_WHILE_FULL_SECONDS = 0.1
# The moment of the call, unlike now(), which stays at the transaction's start.
_DATABASE_NOW = type_coerce(func.clock_timestamp(), DateTime(timezone=True))


class PacerSettings(BaseSettings):
    """The deployment's share of the SEC's 10 requests a second, which counts every machine of a
    company together.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("SEC_")

    requests_per_second: float = Field(default=2, gt=0, le=10)
    max_concurrent_requests: int = Field(default=4, ge=1, le=20)
    # How long after its slot a lease counts as abandoned by a process that died. It only has to
    # outlast one request: 3 times the client's 30 s timeout, which bounds each read, not the
    # whole answer.
    lease_seconds: float = Field(default=90, gt=0)
    # How long a request waits for its turn before the call answers that the SEC is busy. The
    # MCP Hub gives a tool call 30 s, so this leaves about 10 s for the request itself.
    tool_wait_seconds: float = Field(default=20, gt=0)


class _Turn(BaseModel):
    """A turn taken: the lease that holds it, and how long until its slot."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    lease_id: uuid.UUID
    lease_seconds: float
    starts_in_seconds: float


class _PostgresLease:
    """The `Lease` of a turn: its row in `sec_request_leases`."""

    def __init__(self, database: Database, turn: _Turn) -> None:
        self._database: Database = database
        self._turn: _Turn = turn

    async def renew(self) -> None:
        expires_at = _DATABASE_NOW + timedelta(seconds=self._turn.lease_seconds)
        async with self._database.begin() as session:
            await session.execute(
                update(SecRequestLeaseRow)
                .where(SecRequestLeaseRow.id == self._turn.lease_id)
                .values(expires_at=expires_at)
            )


class _LockedPacer(BaseModel):
    """`sec_pacer` as read under its row lock, with the database's time of reading."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    next_slot: datetime
    paused_until: datetime | None
    now: datetime

    def first_free_slot(self) -> datetime:
        return max(self.next_slot, self.now, self.paused_until or self.now)


class PostgresPacer:
    """`RequestPacer` over `sec_pacer` and `sec_request_leases`. The module docstring explains
    turns, slots and leases.
    """

    def __init__(self, database: Database, settings: PacerSettings) -> None:
        self._database: Database = database
        self._settings: PacerSettings = settings
        self._holder: str = socket.gethostname()

    @asynccontextmanager
    async def hold(
        self, kind: str, /, *, lease_seconds: float | None = None
    ) -> AsyncGenerator[Lease]:
        give_up_at = asyncio.get_running_loop().time() + self._settings.tool_wait_seconds
        turn = await self._take_turn(
            kind,
            give_up_at=give_up_at,
            lease_seconds=lease_seconds or self._settings.lease_seconds,
        )
        try:
            await self._wait_for_slot(turn)
            yield _PostgresLease(self._database, turn)
        finally:
            await self._give_back(turn)

    async def pause(self, seconds: float, /) -> None:
        """Moves `paused_until` to `seconds` from now, unless a pause already lasts longer."""
        until = _DATABASE_NOW + timedelta(seconds=seconds)
        async with self._database.begin() as session:
            await session.execute(
                update(SecPacerRow)
                .where(SecPacerRow.id == 1)
                .values(paused_until=func.greatest(SecPacerRow.paused_until, until))
            )

    async def _take_turn(self, kind: str, *, give_up_at: float, lease_seconds: float) -> _Turn:
        """Polls while every lease is out, until `give_up_at`."""
        loop = asyncio.get_running_loop()
        while True:
            turn = await self._try_take_turn(
                kind, time_left=give_up_at - loop.time(), lease_seconds=lease_seconds
            )
            if turn is not None:
                return turn
            if loop.time() + _POLL_WHILE_FULL_SECONDS > give_up_at:
                raise SecBusyError(_POLL_WHILE_FULL_SECONDS)
            await asyncio.sleep(_POLL_WHILE_FULL_SECONDS)

    async def _try_take_turn(
        self, kind: str, *, time_left: float, lease_seconds: float
    ) -> _Turn | None:
        """One transaction under the `sec_pacer` row lock. None when every lease is out; a
        SecBusyError, taking nothing, when the first free slot is further away than `time_left`.
        """
        async with self._database.begin() as session:
            pacer = await self._lock_pacer(session)
            await self._delete_abandoned_leases(session, now=pacer.now)
            if await self._count_leases(session) >= self._settings.max_concurrent_requests:
                return None
            slot = pacer.first_free_slot()
            starts_in_seconds = (slot - pacer.now).total_seconds()
            if starts_in_seconds > time_left:
                raise SecBusyError(starts_in_seconds)
            spacing = timedelta(seconds=1 / self._settings.requests_per_second)
            await session.execute(
                update(SecPacerRow).where(SecPacerRow.id == 1).values(next_slot=slot + spacing)
            )
            lease_id = uuid.uuid4()
            await session.execute(
                insert(SecRequestLeaseRow).values(
                    id=lease_id,
                    holder=self._holder,
                    kind=kind,
                    started_at=pacer.now,
                    expires_at=slot + timedelta(seconds=lease_seconds),
                )
            )
        return _Turn(
            lease_id=lease_id, lease_seconds=lease_seconds, starts_in_seconds=starts_in_seconds
        )

    async def _wait_for_slot(self, turn: _Turn) -> None:
        """Sleeps until the turn's slot. If another request was throttled meanwhile, the call
        answers busy: this slot was handed out before the pause, so sending when the pause ends
        would start alongside the turns spaced after it.
        """
        if turn.starts_in_seconds <= 0:
            return
        await asyncio.sleep(turn.starts_in_seconds)
        pause_left = await self._pause_left_seconds()
        if pause_left > 0:
            raise SecBusyError(pause_left)

    async def _give_back(self, turn: _Turn) -> None:
        async with self._database.begin() as session:
            await session.execute(
                delete(SecRequestLeaseRow).where(SecRequestLeaseRow.id == turn.lease_id)
            )

    async def _lock_pacer(self, session: AsyncSession) -> _LockedPacer:
        """Other processes taking a turn wait here until this transaction ends."""
        row = (
            await session.execute(
                select(SecPacerRow.next_slot, SecPacerRow.paused_until, _DATABASE_NOW)
                .where(SecPacerRow.id == 1)
                .with_for_update()
            )
        ).one()
        return _LockedPacer(next_slot=row[0], paused_until=row[1], now=row[2])

    async def _delete_abandoned_leases(self, session: AsyncSession, *, now: datetime) -> None:
        abandoned = (
            await session.scalars(
                delete(SecRequestLeaseRow)
                .where(SecRequestLeaseRow.expires_at < now)
                .returning(SecRequestLeaseRow.id)
            )
        ).all()
        if abandoned:
            _logger.warning(
                "Deleted the leases of SEC requests whose process stopped mid-request",
                extra={"leases": len(abandoned)},
            )

    async def _count_leases(self, session: AsyncSession) -> int:
        return await session.scalar(select(func.count()).select_from(SecRequestLeaseRow)) or 0

    async def _pause_left_seconds(self) -> float:
        async with self._database() as session:
            paused_until, now = (
                await session.execute(
                    select(SecPacerRow.paused_until, _DATABASE_NOW).where(SecPacerRow.id == 1)
                )
            ).one()
        return (paused_until - now).total_seconds() if paused_until is not None else 0
