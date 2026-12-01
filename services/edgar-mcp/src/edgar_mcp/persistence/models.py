# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

from datetime import datetime
import uuid

from sqlalchemy import CheckConstraint
from sqlalchemy import Computed
from sqlalchemy import DateTime
from sqlalchemy import Double
from sqlalchemy import Index
from sqlalchemy import Integer
from sqlalchemy import JSON
from sqlalchemy import LargeBinary
from sqlalchemy import SmallInteger
from sqlalchemy import Text
from sqlalchemy import text
from sqlalchemy import Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column


class Base(DeclarativeBase):
    """Every table's model subclasses it, so `alembic revision --autogenerate` sees it."""


class KeyValueRow(Base):
    """The table `PostgreSQLStore` keeps the sign-in state in, as it would make it, which the store
    is told not to do: the migrations make every table.
    """

    __tablename__: str = "kv_store"
    __table_args__: tuple[Index, ...] = (
        Index(
            "idx_kv_store_expires_at",
            "expires_at",
            postgresql_where=text("expires_at IS NOT NULL"),
        ),
    )

    collection: Mapped[str] = mapped_column(Text, primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    # JSON on SQLite, where the tests run without Postgres.
    value: Mapped[dict[str, object]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    ttl: Mapped[float | None] = mapped_column(Double)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SecResponseRow(Base):
    """One SEC answer, gzipped, under its URL, with what the cull needs: when it expires, its
    size, and when it was last read.
    """

    __tablename__: str = "sec_response_cache"
    __table_args__: tuple[Index, ...] = (
        Index("ix_sec_response_cache_expires_at", "expires_at"),
        Index("ix_sec_response_cache_last_used_at", "last_used_at"),
    )

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    body: Mapped[bytes] = mapped_column(LargeBinary)
    size_bytes: Mapped[int] = mapped_column(Integer, Computed("octet_length(body)", persisted=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SecPacerRow(Base):
    """The one row every process of the deployment paces its SEC requests by."""

    __tablename__: str = "sec_pacer"
    __table_args__: tuple[CheckConstraint, ...] = (CheckConstraint("id = 1", name="one_row"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    # The earliest start of the next request.
    next_slot: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Set after the SEC answered 403 or 429.
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SecRequestLeaseRow(Base):
    """One SEC request in flight. A process that dies mid-request leaves its row, which the next
    request reclaims once it expires.
    """

    __tablename__: str = "sec_request_leases"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    holder: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
