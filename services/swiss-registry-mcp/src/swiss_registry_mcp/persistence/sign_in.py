import asyncio
from datetime import datetime
from typing import override

import asyncpg
import httpx2
from key_value.aio.stores.postgresql import PostgreSQLStore
from sqlalchemy import DateTime
from sqlalchemy import Double
from sqlalchemy import Index
from sqlalchemy import JSON
from sqlalchemy import Text
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from swiss_registry_mcp.persistence.database import DatabaseSettings
from swiss_registry_mcp.persistence.models import Base

_SQLALCHEMY_ONLY = "prepared_statement_cache_size"
_ASYNCPG_DEFAULT_CACHE = 100


class KeyValueRow(Base):
    """The table `PostgreSQLStore` keeps the sign-ins in, as it would make it. The store is told
    not to make it: the migrations make every table, so autogenerate keeps this one.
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


def sign_in_store(settings: DatabaseSettings) -> PostgreSQLStore:
    """Where the Zitadel sign-ins are kept, in the MCP's database. The auth provider needs it
    before the lifespan opens `Persistence`, and it connects on first use.
    """
    return _SignInStore(settings)


class _SignInStore(PostgreSQLStore):
    """A `PostgreSQLStore` that connects as `DatabaseSettings` says: with its TLS settings and a
    small pool.
    """

    _pool: asyncpg.Pool | None
    _setup_gate: asyncio.Lock
    _settings: DatabaseSettings
    _dsn: str
    _statement_cache_size: int

    def __init__(self, settings: DatabaseSettings) -> None:
        dsn, statement_cache_size = _asyncpg_dsn(settings.connection_url)
        super().__init__(url=dsn, table_name=KeyValueRow.__tablename__, auto_create=False)
        self._settings = settings
        self._setup_gate = asyncio.Lock()
        self._dsn = dsn
        self._statement_cache_size = statement_cache_size

    @override
    async def setup(self) -> None:
        # A failed setup is closed after the base class's own lock is released. The gate keeps
        # a concurrent first call from opening a pool that this close would then close too.
        if self._setup_complete:
            return
        async with self._setup_gate:
            await super().setup()

    @override
    async def _setup(self) -> None:
        # The base class closes the pool on a failed setup but keeps it, so a retry would reuse it.
        try:
            await super()._setup()
        except Exception:
            self._pool = None
            raise

    @override
    async def _create_pool(self) -> asyncpg.Pool:
        return await asyncpg.create_pool(  # pyright: ignore[reportUnknownMemberType]
            self._dsn,
            min_size=1,
            max_size=self._settings.pool_size,
            statement_cache_size=self._statement_cache_size,
            **self._settings.connect_args,
        )


def _asyncpg_dsn(url: str) -> tuple[str, int]:
    """The DSN without the SQLAlchemy-only cache option, and that option as asyncpg's argument."""
    parsed = httpx2.URL(url.replace("postgresql+asyncpg", "postgresql", 1))
    cache_size = parsed.params.get(_SQLALCHEMY_ONLY) or str(_ASYNCPG_DEFAULT_CACHE)
    dsn = str(parsed.copy_remove_param(_SQLALCHEMY_ONLY))
    return dsn, int(cache_size)
