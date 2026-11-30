"""The SEC limiter, in Postgres, so every process and pod of a deployment shares one budget: a
rolling update's second pod cannot double the rate, and a pause after throttling survives a
restart. Two limits hold together. Request starts are spaced `1 / requests_per_second` apart,
which is what the SEC measures, and at most `max_concurrent_requests` are in flight. The
database's clock decides every time, so the pods' clocks never matter.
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

from edgar_mcp.persistence.database import Database
from edgar_mcp.persistence.models import SecPacerRow
from edgar_mcp.persistence.models import SecRequestLeaseRow
from edgar_mcp.shared import SecBusyError

_logger = logging.getLogger(__name__)
_RETRY_FULL_EVERY_SECONDS = 0.1
# The database's clock, not the transaction's start, so a wait is measured to the moment.
_NOW = type_coerce(func.clock_timestamp(), DateTime(timezone=True))


class PacerSettings(BaseSettings):
    """The deployment's share of the SEC's 10 requests a second, which counts every machine of a
    company together.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("SEC_")

    requests_per_second: float = Field(default=2, gt=0, le=10)
    max_concurrent_requests: int = Field(default=4, ge=1, le=20)
    # A lease older than this belongs to a process that died mid-request, and is reclaimed. It
    # counts from the request's slot, so it only has to outlast the request: 3 times the client's
    # 30 s timeout, which bounds each connect and read rather than the whole answer.
    lease_seconds: float = Field(default=90, gt=0)
    # How long a request waits for its turn before the call answers that the SEC is busy.
    tool_wait_seconds: float = Field(default=15, gt=0)


class PostgresPacer:
    """`RequestPacer` over `sec_pacer` and `sec_request_leases`."""

    def __init__(self, database: Database, settings: PacerSettings) -> None:
        self._database: Database = database
        self._settings: PacerSettings = settings
        self._holder: str = socket.gethostname()

    @asynccontextmanager
    async def hold(self, kind: str, /) -> AsyncGenerator[None]:
        deadline = asyncio.get_running_loop().time() + self._settings.tool_wait_seconds
        lease, wait = await self._acquire(kind, deadline=deadline)
        try:
            if wait > 0:
                await asyncio.sleep(wait)
                await self._wait_out_a_pause(deadline)
            yield
        finally:
            await self._release(lease)

    async def pause(self, seconds: float, /) -> None:
        until = _NOW + timedelta(seconds=seconds)
        async with self._database.begin() as session:
            await session.execute(
                update(SecPacerRow)
                .where(SecPacerRow.id == 1)
                .values(
                    paused_until=func.greatest(
                        func.coalesce(SecPacerRow.paused_until, until), until
                    )
                )
            )

    async def _acquire(self, kind: str, *, deadline: float) -> tuple[uuid.UUID, float]:
        """A lease in flight, and how long to wait before sending. Retries while every lease is
        taken, until `deadline`.
        """
        loop = asyncio.get_running_loop()
        while True:
            acquired = await self._try_acquire(kind, budget=deadline - loop.time())
            if acquired is not None:
                return acquired
            if loop.time() + _RETRY_FULL_EVERY_SECONDS > deadline:
                raise SecBusyError(_RETRY_FULL_EVERY_SECONDS)
            await asyncio.sleep(_RETRY_FULL_EVERY_SECONDS)

    async def _try_acquire(self, kind: str, *, budget: float) -> tuple[uuid.UUID, float] | None:
        """One short transaction. The row lock on `sec_pacer` makes acquirers take turns, each
        for about a millisecond. None when every lease is taken.
        """
        async with self._database.begin() as session:
            next_slot, paused_until, now = (
                await session.execute(
                    select(SecPacerRow.next_slot, SecPacerRow.paused_until, _NOW)
                    .where(SecPacerRow.id == 1)
                    .with_for_update()
                )
            ).one()
            reclaimed = (
                await session.scalars(
                    delete(SecRequestLeaseRow)
                    .where(SecRequestLeaseRow.expires_at < now)
                    .returning(SecRequestLeaseRow.id)
                )
            ).all()
            if reclaimed:
                _logger.warning(
                    "Reclaimed the leases of SEC requests whose process stopped mid-request",
                    extra={"leases": len(reclaimed)},
                )
            in_flight = await session.scalar(select(func.count()).select_from(SecRequestLeaseRow))
            if (in_flight or 0) >= self._settings.max_concurrent_requests:
                return None
            slot: datetime = max(next_slot, now, paused_until or now)
            wait = (slot - now).total_seconds()
            if wait > budget:
                raise SecBusyError(wait)
            lease = uuid.uuid4()
            spacing = timedelta(seconds=1 / self._settings.requests_per_second)
            await session.execute(
                update(SecPacerRow).where(SecPacerRow.id == 1).values(next_slot=slot + spacing)
            )
            await session.execute(
                insert(SecRequestLeaseRow).values(
                    id=lease,
                    holder=self._holder,
                    kind=kind,
                    started_at=now,
                    expires_at=slot + timedelta(seconds=self._settings.lease_seconds),
                )
            )
        return lease, wait

    async def _wait_out_a_pause(self, deadline: float) -> None:
        """A pause set while this turn waited for its slot holds the turn back too, or makes the
        call busy when it lasts past `deadline`.
        """
        async with self._database() as session:
            paused_until, now = (
                await session.execute(
                    select(SecPacerRow.paused_until, _NOW).where(SecPacerRow.id == 1)
                )
            ).one()
        if paused_until is None or paused_until <= now:
            return
        remaining = (paused_until - now).total_seconds()
        if asyncio.get_running_loop().time() + remaining > deadline:
            raise SecBusyError(remaining)
        await asyncio.sleep(remaining)

    async def _release(self, lease: uuid.UUID) -> None:
        async with self._database.begin() as session:
            await session.execute(delete(SecRequestLeaseRow).where(SecRequestLeaseRow.id == lease))
