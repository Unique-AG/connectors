from datetime import datetime

from sqlalchemy import DateTime
from sqlalchemy import Text
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column


class Base(DeclarativeBase):
    """Every table's model subclasses it, so `alembic revision --autogenerate` sees it."""


class JobRow(Base):
    """The server's record of a job: its lease, the pool user its Unique calls go as, reserved
    at `started_at` for the opaque key of the OAuth client that started it and ended at
    `ended_at`, and its chat record, the chat it opened and when, and when that chat is deleted.
    A job whose lease has ended counts toward no cap. A lead's job keeps the `generated_at` of the
    drawing its network was first sealed to, or "" when that first seal found none, so every
    later read seals the same one.
    """

    __tablename__: str = "jobs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, index=True)
    client_key: Mapped[str] = mapped_column(Text, index=True)
    chat_id: Mapped[str | None] = mapped_column(Text, unique=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    chat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delete_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    drawing: Mapped[str | None] = mapped_column(Text)


class PersonRow(Base):
    """A person id a run's answer gave the OAuth client with the opaque key `client_key`: a
    `cw-…` client id or an `nc-…` candidate id, and the pool user whose files the space keeps it
    in, the only one a later job about that person may run as.
    """

    __tablename__: str = "person_ids"

    client_key: Mapped[str] = mapped_column(Text, primary_key=True)
    person_id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FailureRow(Base):
    """Why the job whose chat was `chat_id` failed, kept once its chat is deleted and the job
    forgotten, until its job id expires at `forget_after`.
    """

    __tablename__: str = "failures"

    chat_id: Mapped[str] = mapped_column(Text, primary_key=True)
    reason: Mapped[str] = mapped_column(Text)
    forget_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
