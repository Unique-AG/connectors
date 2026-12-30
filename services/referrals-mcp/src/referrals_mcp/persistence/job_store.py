"""The server's record of each job, which outlives a restart: its lease of a pool user, which
counts toward the caps until its run ends, and its chat record, the chat it opened as that user,
kept until the MCP deletes it.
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
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects import sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from referrals_mcp.persistence.database import Database
from referrals_mcp.persistence.models import Base
from referrals_mcp.persistence.models import FailureRow
from referrals_mcp.persistence.models import JobRow
from referrals_mcp.persistence.models import PersonRow

# Held while a lease is reserved, so two servers on one database never both see the last place.
_LEASE_LOCK = 0x7265_6665_7272
_LEASED = JobRow.ended_at.is_(None)


class JobRecord(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    id: str
    user_id: str
    chat_id: str | None
    # Seconds since the epoch, as is `chat_at`, when the chat was recorded.
    started_at: float
    chat_at: float | None = None
    # Whether its lease ended, so it counts toward no cap.
    lease_ended: bool = False


class LeaseRefusal(BaseModel):
    """No lease: the cap that is full, and when the oldest job it counts started. `user` is the
    cap of the one pool user a job was bound to.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    cap: Literal["client", "server", "user"]
    oldest_started_at: float


class JobStore:
    def __init__(self, database: Database) -> None:
        self._database: Database = database
        self._reserving: asyncio.Lock = asyncio.Lock()

    async def reserve_lease(
        self,
        *,
        users: Sequence[str],
        per_user: int,
        client_key: str,
        client_cap: int | None,
        now: float,
        bound_to: str | None = None,
    ) -> JobRecord | LeaseRefusal:
        """Leases the user of `users` with the fewest leases, the first of them on a tie, to a
        new job, unless `client_key` holds `client_cap` leases or every user holds `per_user`.
        A job `bound_to` a user leases that user or none, whether it is in `users` or not.
        """
        candidates = users if bound_to is None else [bound_to]
        async with self._reserving, self._database.begin() as session:
            await _lock(session)
            if client_cap is not None:
                count, oldest = (
                    await session.execute(
                        select(func.count(), func.min(JobRow.started_at)).where(
                            JobRow.client_key == client_key, _LEASED
                        )
                    )
                ).one()
                if count >= client_cap:
                    return LeaseRefusal(cap="client", oldest_started_at=_seconds(oldest))
            # Each user's leases and when the oldest started, in one statement, so both come
            # from the same snapshot even while other leases end.
            per_user_rows = (
                await session.execute(
                    select(JobRow.user_id, func.count(), func.min(JobRow.started_at))
                    .where(JobRow.user_id.in_(candidates), _LEASED)
                    .group_by(JobRow.user_id)
                )
            ).all()
            leased = {user: count for user, count, _ in per_user_rows}
            user = min(candidates, key=lambda user: leased.get(user, 0))
            if leased.get(user, 0) >= per_user:
                # Every user is full, so each has a row, and the oldest job is in one of them.
                oldest = min(started for _, _, started in per_user_rows)
                return LeaseRefusal(
                    cap="server" if bound_to is None else "user",
                    oldest_started_at=_seconds(oldest),
                )
            job = JobRecord(id=uuid.uuid4().hex, user_id=user, chat_id=None, started_at=now)
            session.add(
                JobRow(
                    id=job.id,
                    user_id=user,
                    client_key=client_key,
                    chat_id=None,
                    started_at=datetime.fromtimestamp(now, UTC),
                )
            )
            return job

    async def record_people(
        self, client_key: str, person_ids: Sequence[str], *, user_id: str, at: float
    ) -> None:
        """Records that the space keeps `person_ids` in the files of `user_id`, for the OAuth
        client with the opaque key `client_key`. An id recorded before moves to `user_id`.
        """
        if not person_ids:
            return
        recorded_at = datetime.fromtimestamp(at, UTC)
        async with self._database.begin() as session:
            insert = _insert(session, PersonRow).values(
                [
                    {
                        "client_key": client_key,
                        "person_id": person_id,
                        "user_id": user_id,
                        "recorded_at": recorded_at,
                    }
                    # In one order on every server, so two upserts never lock rows crosswise.
                    for person_id in sorted(set(person_ids))
                ]
            )
            _ = await session.execute(
                insert.on_conflict_do_update(
                    index_elements=[PersonRow.client_key, PersonRow.person_id],
                    set_={"user_id": insert.excluded.user_id, "recorded_at": recorded_at},
                )
            )

    async def person_user(self, client_key: str, person_id: str) -> str | None:
        """The pool user whose files keep `person_id` for the OAuth client `client_key`, or None
        when no answer gave that client the id.
        """
        async with self._database() as session:
            return (
                await session.execute(
                    select(PersonRow.user_id).where(
                        PersonRow.client_key == client_key, PersonRow.person_id == person_id
                    )
                )
            ).scalar_one_or_none()

    async def record_chat(
        self, job_id: str, chat_id: str, *, at: float, delete_after: float
    ) -> bool:
        """Records the chat the job opened, at `at`, to be deleted after `delete_after`, and
        returns whether the job was still there to record it on.
        """
        async with self._database.begin() as session:
            recorded = await session.execute(
                update(JobRow)
                .where(JobRow.id == job_id)
                .values(
                    chat_id=chat_id,
                    chat_at=datetime.fromtimestamp(at, UTC),
                    delete_after=datetime.fromtimestamp(delete_after, UTC),
                )
                .returning(JobRow.id)
            )
            return recorded.scalar_one_or_none() is not None

    async def end_lease(self, chat_id: str, *, at: float) -> bool:
        """Ends, at `at`, the lease of the job whose run is in `chat_id`, and returns whether it
        did: not when the lease had ended already. Its chat record stays.
        """
        async with self._database.begin() as session:
            ended = await session.execute(
                update(JobRow)
                .where(JobRow.chat_id == chat_id, _LEASED)
                .values(ended_at=datetime.fromtimestamp(at, UTC))
                .returning(JobRow.id)
            )
            return ended.scalar_one_or_none() is not None

    async def lease_ended(self, chat_id: str) -> bool:
        """Whether the job whose run is in `chat_id` is on record with its lease ended."""
        async with self._database() as session:
            ended = await session.execute(
                select(JobRow.id).where(JobRow.chat_id == chat_id, JobRow.ended_at.is_not(None))
            )
            return ended.scalar_one_or_none() is not None

    async def time_out(self, chat_id: str, *, at: float) -> bool:
        """Ends, at `at`, the lease of the job whose run in `chat_id` is past its time and has
        the sweep delete that chat from then on, in one step, so a call that reads the run's
        answer later finds it timed out. Returns whether it did: not when the lease had ended.
        """
        async with self._database.begin() as session:
            timed_out = await session.execute(
                update(JobRow)
                .where(JobRow.chat_id == chat_id, _LEASED)
                .values(
                    ended_at=datetime.fromtimestamp(at, UTC),
                    delete_after=datetime.fromtimestamp(at, UTC),
                )
                .returning(JobRow.id)
            )
            return timed_out.scalar_one_or_none() is not None

    async def end_lease_with_answer(
        self, chat_id: str, *, at: float
    ) -> Literal["ended", "ended before", "timed out", "gone"]:
        """Ends, at `at`, the lease of the job whose run in `chat_id` a call read the answer of,
        and says how the job stands, in one transaction: `ended` by this call, `ended before`
        with its chat kept for the answer, `timed out` by the sweep, whose lease end and deletion
        time are one moment, or `gone`, forgotten, so its chat gives no more answers.
        """
        async with self._database.begin() as session:
            ended = await session.execute(
                update(JobRow)
                .where(JobRow.chat_id == chat_id, _LEASED)
                .values(ended_at=datetime.fromtimestamp(at, UTC))
                .returning(JobRow.id)
            )
            if ended.scalar_one_or_none() is not None:
                return "ended"
            timed_out = (
                await session.execute(
                    select(JobRow.delete_after <= JobRow.ended_at).where(JobRow.chat_id == chat_id)
                )
            ).one_or_none()
            if timed_out is None:
                return "gone"
            return "timed out" if timed_out[0] else "ended before"

    async def delete_chat_soon(self, chat_id: str, *, at: float) -> None:
        """Has the sweep delete `chat_id` from `at` on, unless it is due sooner: a timeout's
        moment stays, so the timeout stays one decision.
        """
        at_time = datetime.fromtimestamp(at, UTC)
        async with self._database.begin() as session:
            _ = await session.execute(
                update(JobRow)
                .where(JobRow.chat_id == chat_id, JobRow.delete_after > at_time)
                .values(delete_after=at_time)
            )

    async def drawing(self, chat_id: str) -> str | None:
        """The drawing the lead's job in `chat_id` keeps, if it keeps one."""
        async with self._database() as session:
            return (
                await session.execute(select(JobRow.drawing).where(JobRow.chat_id == chat_id))
            ).scalar_one_or_none()

    async def keep_drawing(self, chat_id: str, generated_at: str) -> str | None:
        """Keeps `generated_at` as the drawing of the lead's job in `chat_id` unless it keeps one
        already, and returns the one it keeps; None when the job is forgotten.
        """
        async with self._database.begin() as session:
            _ = await session.execute(
                update(JobRow)
                .where(JobRow.chat_id == chat_id, JobRow.drawing.is_(None))
                .values(drawing=generated_at)
            )
            return (
                await session.execute(select(JobRow.drawing).where(JobRow.chat_id == chat_id))
            ).scalar_one_or_none()

    async def record_failure(self, chat_id: str, reason: str, *, forget_after: float) -> None:
        """Keeps `reason` as why the job of `chat_id` failed until `forget_after`, unless a reason
        is kept already.
        """
        async with self._database.begin() as session:
            _ = await session.execute(
                _insert(session, FailureRow)
                .values(
                    chat_id=chat_id,
                    reason=reason,
                    forget_after=datetime.fromtimestamp(forget_after, UTC),
                )
                .on_conflict_do_nothing()
            )

    async def failure(self, chat_id: str) -> str | None:
        """Why the job of `chat_id` failed, if it did."""
        async with self._database() as session:
            return (
                await session.execute(
                    select(FailureRow.reason).where(FailureRow.chat_id == chat_id)
                )
            ).scalar_one_or_none()

    async def forget_failures(self, now: float) -> None:
        """Forgets the failures of the jobs whose id has expired by `now`."""
        async with self._database.begin() as session:
            _ = await session.execute(
                delete(FailureRow).where(
                    FailureRow.forget_after <= datetime.fromtimestamp(now, UTC)
                )
            )

    async def forget(self, job_id: str) -> None:
        """Forgets the job: its lease, if it still holds one, and its chat record."""
        async with self._database.begin() as session:
            _ = await session.execute(delete(JobRow).where(JobRow.id == job_id))

    async def forget_chatless(self, cutoff: float) -> None:
        """Forgets the jobs that reserved their lease before `cutoff` and have recorded no chat,
        so never one whose chat is recorded meanwhile.
        """
        async with self._database.begin() as session:
            _ = await session.execute(
                delete(JobRow).where(
                    JobRow.started_at < datetime.fromtimestamp(cutoff, UTC),
                    JobRow.chat_id.is_(None),
                )
            )

    async def forget_by_chat(self, chat_id: str) -> None:
        """Forgets the job whose chat is `chat_id`, if any."""
        async with self._database.begin() as session:
            _ = await session.execute(delete(JobRow).where(JobRow.chat_id == chat_id))

    async def leases_started_before(self, cutoff: float) -> list[JobRecord]:
        """The jobs that reserved their lease before `cutoff`, whether it has ended or not."""
        return await self._records(JobRow.started_at < datetime.fromtimestamp(cutoff, UTC))

    async def leases_running_since(self, cutoff: float) -> list[JobRecord]:
        """The jobs that reserved their lease at `cutoff` or later, recorded a chat and still
        hold the lease.
        """
        return await self._records(
            JobRow.started_at >= datetime.fromtimestamp(cutoff, UTC),
            JobRow.chat_id.is_not(None),
            _LEASED,
        )

    async def chats_due(self, now: float) -> list[JobRecord]:
        """The jobs whose chat is to be deleted by `now`."""
        return await self._records(
            JobRow.chat_id.is_not(None),
            JobRow.delete_after <= datetime.fromtimestamp(now, UTC),
        )

    async def _records(self, *where: ColumnElement[bool]) -> list[JobRecord]:
        async with self._database() as session:
            rows = (
                await session.execute(select(JobRow).where(*where).order_by(JobRow.started_at))
            ).scalars()
            return [
                JobRecord(
                    id=row.id,
                    user_id=row.user_id,
                    chat_id=row.chat_id,
                    started_at=_seconds(row.started_at),
                    chat_at=None if row.chat_at is None else _seconds(row.chat_at),
                    lease_ended=row.ended_at is not None,
                )
                for row in rows
            ]


async def _lock(session: AsyncSession) -> None:
    if session.get_bind().dialect.name == "postgresql":
        _ = await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LEASE_LOCK})


def _insert(session: AsyncSession, row: type[Base]) -> postgresql.Insert | sqlite.Insert:
    dialect = postgresql if session.get_bind().dialect.name == "postgresql" else sqlite
    return dialect.insert(row)


def _seconds(at: datetime) -> float:
    # SQLite, which the tests use, gives a naive datetime back.
    return (at if at.tzinfo is not None else at.replace(tzinfo=UTC)).timestamp()
