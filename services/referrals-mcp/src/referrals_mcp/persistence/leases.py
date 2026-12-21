"""The leases of the pool users: which user each job's Unique calls go as, for which OAuth
client, and in which chat. The leases whose run has not ended are the running-job caps, and
every lease is the record of a chat the MCP has to delete, and when, so they outlive a restart.
"""

import asyncio
from collections.abc import Sequence
from datetime import datetime
from datetime import UTC
from typing import ClassVar, Literal
import uuid

from pydantic import BaseModel
from pydantic import ConfigDict
from sqlalchemy import ColumnElement
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from referrals_mcp.persistence.database import Database
from referrals_mcp.persistence.models import LeaseRow

# Held while a lease is taken, so two servers on one database never both see the last place.
_LEASE_LOCK = 0x7265_6665_7272
_RUNNING = LeaseRow.ended_at.is_(None)


class Lease(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    id: str
    user_id: str
    chat_id: str | None
    # Seconds since the epoch, as is `chat_at`, when the chat was recorded.
    started_at: float
    chat_at: float | None = None
    # Whether its run was seen to end, so it counts toward no cap.
    ended: bool = False


class LeaseRefusal(BaseModel):
    """No lease: the cap that is full, and when the oldest job it counts started."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    cap: Literal["client", "server"]
    oldest_started_at: float


class LeaseStore:
    def __init__(self, database: Database) -> None:
        self._database: Database = database
        self._taking: asyncio.Lock = asyncio.Lock()

    async def take(
        self,
        *,
        users: Sequence[str],
        per_user: int,
        client_key: str,
        client_cap: int | None,
        now: float,
    ) -> Lease | LeaseRefusal:
        """Leases the user of `users` with the fewest running jobs, the first of them on a tie,
        unless `client_key` has `client_cap` running or every user has `per_user`.
        """
        async with self._taking, self._database.begin() as session:
            await _lock(session)
            if client_cap is not None:
                count, oldest = (
                    await session.execute(
                        select(func.count(), func.min(LeaseRow.started_at)).where(
                            LeaseRow.client_key == client_key, _RUNNING
                        )
                    )
                ).one()
                if count >= client_cap:
                    return LeaseRefusal(cap="client", oldest_started_at=_seconds(oldest))
            # Each user's running jobs and when the oldest started, in one statement, so both
            # come from the same snapshot even while other leases end.
            per_user_rows = (
                await session.execute(
                    select(LeaseRow.user_id, func.count(), func.min(LeaseRow.started_at))
                    .where(LeaseRow.user_id.in_(users), _RUNNING)
                    .group_by(LeaseRow.user_id)
                )
            ).all()
            running = {user: count for user, count, _ in per_user_rows}
            user = min(users, key=lambda user: running.get(user, 0))
            if running.get(user, 0) >= per_user:
                # Every user is full, so each has a row, and the oldest job is in one of them.
                oldest = min(started for _, _, started in per_user_rows)
                return LeaseRefusal(cap="server", oldest_started_at=_seconds(oldest))
            lease = Lease(id=uuid.uuid4().hex, user_id=user, chat_id=None, started_at=now)
            session.add(
                LeaseRow(
                    id=lease.id,
                    user_id=user,
                    client_key=client_key,
                    chat_id=None,
                    started_at=datetime.fromtimestamp(now, UTC),
                )
            )
            return lease

    async def attach(self, lease_id: str, chat_id: str, *, at: float, delete_after: float) -> bool:
        """Records the chat the lease's job opened, at `at`, to be deleted after `delete_after`,
        and returns whether the lease was still there to record it on.
        """
        async with self._database.begin() as session:
            attached = await session.execute(
                update(LeaseRow)
                .where(LeaseRow.id == lease_id)
                .values(
                    chat_id=chat_id,
                    chat_at=datetime.fromtimestamp(at, UTC),
                    delete_after=datetime.fromtimestamp(delete_after, UTC),
                )
                .returning(LeaseRow.id)
            )
            return attached.scalar_one_or_none() is not None

    async def mark_ended(self, chat_id: str, *, at: float) -> None:
        """Records that the run in `chat_id` ended at `at`, unless it was seen to end before, so
        its lease counts toward no cap.
        """
        async with self._database.begin() as session:
            _ = await session.execute(
                update(LeaseRow)
                .where(LeaseRow.chat_id == chat_id, _RUNNING)
                .values(ended_at=datetime.fromtimestamp(at, UTC))
            )

    async def delete_soon(self, chat_id: str, *, at: float) -> None:
        """Has the sweep delete `chat_id` from `at` on."""
        async with self._database.begin() as session:
            _ = await session.execute(
                update(LeaseRow)
                .where(LeaseRow.chat_id == chat_id)
                .values(delete_after=datetime.fromtimestamp(at, UTC))
            )

    async def release(self, lease_id: str) -> None:
        async with self._database.begin() as session:
            _ = await session.execute(delete(LeaseRow).where(LeaseRow.id == lease_id))

    async def release_chatless(self, lease_id: str) -> None:
        """Releases the lease unless its job has recorded a chat on it meanwhile."""
        async with self._database.begin() as session:
            _ = await session.execute(
                delete(LeaseRow).where(LeaseRow.id == lease_id, LeaseRow.chat_id.is_(None))
            )

    async def release_by_chat(self, chat_id: str) -> None:
        """Releases the lease of the job running in `chat_id`, if any."""
        async with self._database.begin() as session:
            _ = await session.execute(delete(LeaseRow).where(LeaseRow.chat_id == chat_id))

    async def started_before(self, cutoff: float) -> list[Lease]:
        return await self._leases(LeaseRow.started_at < datetime.fromtimestamp(cutoff, UTC))

    async def running_since(self, cutoff: float) -> list[Lease]:
        """The leases started at `cutoff` or later whose run, in a chat, has not ended."""
        return await self._leases(
            LeaseRow.started_at >= datetime.fromtimestamp(cutoff, UTC),
            LeaseRow.chat_id.is_not(None),
            _RUNNING,
        )

    async def due(self, now: float) -> list[Lease]:
        """The leases whose chat is to be deleted by `now`."""
        return await self._leases(
            LeaseRow.chat_id.is_not(None),
            LeaseRow.delete_after <= datetime.fromtimestamp(now, UTC),
        )

    async def _leases(self, *where: ColumnElement[bool]) -> list[Lease]:
        async with self._database() as session:
            rows = (
                await session.execute(select(LeaseRow).where(*where).order_by(LeaseRow.started_at))
            ).scalars()
            return [
                Lease(
                    id=row.id,
                    user_id=row.user_id,
                    chat_id=row.chat_id,
                    started_at=_seconds(row.started_at),
                    chat_at=None if row.chat_at is None else _seconds(row.chat_at),
                    ended=row.ended_at is not None,
                )
                for row in rows
            ]


async def _lock(session: AsyncSession) -> None:
    if session.get_bind().dialect.name == "postgresql":
        _ = await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LEASE_LOCK})


def _seconds(at: datetime) -> float:
    # SQLite, which the tests use, gives a naive datetime back.
    return (at if at.tzinfo is not None else at.replace(tzinfo=UTC)).timestamp()
