"""The SEC limiter every process of a deployment shares, kept in Postgres.

The SEC allows a company 10 requests a second across all its machines, and blocks it for about
10 minutes when it goes over. So a request is only sent during a *turn*, and a turn is two rows
written in one transaction:

- A **slot** in `sec_pacer`: the moment the request may start. Slots are handed out
  `1 / requests_per_second` apart from `next_slot`, which spaces the starts the way the SEC
  measures them, and never before `paused_until`, which is set after the SEC throttled us.
- A **lease** in `sec_request_leases`: proof the turn is out. At most `max_concurrent_requests`
  exist, and a turn still waiting for its slot counts. A process that dies keeps its leases until
  they expire, `lease_seconds` after their slot; the next turn taken deletes them.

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
from math import ceil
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
from sqlalchemy import text
from sqlalchemy import type_coerce
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from edgar_mcp.persistence.database import Database
from edgar_mcp.persistence.models import SecPacerRow
from edgar_mcp.persistence.models import SecRequestLeaseRow
from edgar_mcp.shared import SecBusyError
from edgar_mcp.shared import seconds_left

_logger = logging.getLogger(__name__)
_POLL_WHILE_FULL_SECONDS = 0.1
_LOCK_NOT_AVAILABLE = "55P03"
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
    # How long a request waits for its turn before the call answers that the SEC is busy. A tool
    # call waits only as long as its deadline leaves, if that is shorter.
    tool_wait_seconds: float = Field(default=20, gt=0)


class _Turn(BaseModel):
    """A turn taken: the lease that holds it, and how long until its slot."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    lease_id: uuid.UUID
    starts_in_seconds: float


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
    async def hold(self, kind: str, /) -> AsyncGenerator[None]:
        wait_seconds = self._settings.tool_wait_seconds
        if (call_left := seconds_left()) is not None:
            wait_seconds = min(wait_seconds, call_left)
        give_up_at = asyncio.get_running_loop().time() + wait_seconds
        turn = await self._take_turn(kind, give_up_at=give_up_at)
        try:
            await self._wait_for_slot(turn)
            yield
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

    async def _take_turn(self, kind: str, *, give_up_at: float) -> _Turn:
        """Polls while every lease is out, until `give_up_at`."""
        loop = asyncio.get_running_loop()
        while True:
            turn = await self._try_take_turn(kind, give_up_at=give_up_at)
            if turn is not None:
                return turn
            if loop.time() + _POLL_WHILE_FULL_SECONDS > give_up_at:
                raise SecBusyError(_POLL_WHILE_FULL_SECONDS)
            await asyncio.sleep(_POLL_WHILE_FULL_SECONDS)

    async def _try_take_turn(self, kind: str, *, give_up_at: float) -> _Turn | None:
        """One transaction under the `sec_pacer` row lock. None when every lease is out; a
        SecBusyError, taking nothing, when the lock or the first free slot is past `give_up_at`.
        """
        loop = asyncio.get_running_loop()
        async with self._database.begin() as session:
            pacer = await self._lock_pacer(session, give_up_at=give_up_at)
            await self._delete_abandoned_leases(session, now=pacer.now)
            if await self._count_leases(session) >= self._settings.max_concurrent_requests:
                return None
            slot = pacer.first_free_slot()
            starts_in_seconds = (slot - pacer.now).total_seconds()
            if starts_in_seconds > give_up_at - loop.time():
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
                    expires_at=slot + timedelta(seconds=self._settings.lease_seconds),
                )
            )
        return _Turn(lease_id=lease_id, starts_in_seconds=starts_in_seconds)

    async def _wait_for_slot(self, turn: _Turn) -> None:
        """Sleeps until the turn's slot. If another request was throttled meanwhile, the call
        answers busy: this slot was handed out before the pause, so sending when the pause ends
        would start alongside the turns spaced after it.
        """
        if turn.starts_in_seconds <= 0:
            return
        await asyncio.sleep(turn.starts_in_seconds)
        try:
            async with asyncio.timeout(seconds_left()):
                pause_left = await self._pause_left_seconds()
        except TimeoutError:
            raise SecBusyError(_POLL_WHILE_FULL_SECONDS) from None
        if pause_left > 0:
            raise SecBusyError(pause_left)

    async def _give_back(self, turn: _Turn) -> None:
        async with self._database.begin() as session:
            await session.execute(
                delete(SecRequestLeaseRow).where(SecRequestLeaseRow.id == turn.lease_id)
            )

    async def _lock_pacer(self, session: AsyncSession, *, give_up_at: float) -> _LockedPacer:
        """Waits for a pooled connection, then for the row lock other processes hold while taking
        a turn, both until `give_up_at`, after which the call answers busy and takes nothing.
        """
        loop = asyncio.get_running_loop()
        if give_up_at <= loop.time():
            raise SecBusyError(_POLL_WHILE_FULL_SECONDS)
        try:
            async with asyncio.timeout_at(give_up_at):
                await session.connection()
        except TimeoutError:
            raise SecBusyError(_POLL_WHILE_FULL_SECONDS) from None
        wait_seconds = give_up_at - loop.time()
        if wait_seconds <= 0:
            raise SecBusyError(_POLL_WHILE_FULL_SECONDS)
        await session.execute(text(f"SET LOCAL lock_timeout = '{ceil(wait_seconds * 1000)}ms'"))
        try:
            row = (
                await session.execute(
                    select(SecPacerRow.next_slot, SecPacerRow.paused_until, _DATABASE_NOW)
                    .where(SecPacerRow.id == 1)
                    .with_for_update()
                )
            ).one()
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) != _LOCK_NOT_AVAILABLE:
                raise
            raise SecBusyError(_POLL_WHILE_FULL_SECONDS) from None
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
