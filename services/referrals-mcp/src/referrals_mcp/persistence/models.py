from datetime import datetime

from sqlalchemy import DateTime
from sqlalchemy import Text
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column


class Base(DeclarativeBase):
    """Every table's model subclasses it, so `alembic revision --autogenerate` sees it."""


class LeaseRow(Base):
    """A job's hold on a pool user: the user its Unique calls go as, the opaque key of the OAuth
    client that started it, its chat once opened and when, when it started, when its run was seen
    to end, and when its chat is deleted. An ended lease counts toward no cap, and only remembers
    the chat that keeps the job's answer until then.
    """

    __tablename__: str = "job_leases"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, index=True)
    client_key: Mapped[str] = mapped_column(Text, index=True)
    chat_id: Mapped[str | None] = mapped_column(Text, unique=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    chat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delete_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
