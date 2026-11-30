# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

from datetime import datetime

from sqlalchemy import DateTime
from sqlalchemy import Double
from sqlalchemy import Index
from sqlalchemy import JSON
from sqlalchemy import Text
from sqlalchemy import text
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
