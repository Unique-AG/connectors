"""The cache of the SEC's answers, one row per URL in `sec_response_cache`.

- A row is **fresh** until `expires_at`, which the caller sets per kind of URL: a filing never
  changes and lives a year, a company's filing list lives half an hour. An expired row is never
  returned, and the next cull deletes it.
- `last_used_at` orders the rows for eviction. A read moves it forward at most once a minute, so
  a popular row is not rewritten on every hit.
- The bodies are gzipped, and `size_bytes` is their size as stored. Every 15 minutes the cull
  deletes the expired rows, then the least recently used until the rest fit in `max_bytes`.
"""

import asyncio
from datetime import timedelta
import gzip
import logging
from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict
from sqlalchemy import BigInteger
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy import tuple_
from sqlalchemy import type_coerce
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from edgar_mcp.persistence.database import Database
from edgar_mcp.persistence.models import SecResponseRow
from edgar_mcp.shared import CachedResponse

_logger = logging.getLogger(__name__)
_TOUCH_AT_MOST_EVERY = timedelta(minutes=1)


class ResponseCacheSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("RESPONSE_CACHE_")

    # Past this size of gzipped bodies, each cull deletes the least recently read answers.
    max_bytes: int = Field(default=2_000_000_000, ge=1)


class PostgresResponseCache:
    """`ResponseCache` over `sec_response_cache`, with the cull the server lifespan runs. The
    module docstring explains freshness and eviction.
    """

    def __init__(self, database: Database, settings: ResponseCacheSettings) -> None:
        self._database: Database = database
        self._max_bytes: int = settings.max_bytes

    async def get(self, key: str, /) -> CachedResponse | None:
        fresh_row = select(
            SecResponseRow.body,
            SecResponseRow.content_type,
            SecResponseRow.fetched_at,
            (SecResponseRow.last_used_at < func.now() - _TOUCH_AT_MOST_EVERY).label("touch_due"),
        ).where(SecResponseRow.key == key, SecResponseRow.expires_at > func.now())
        async with self._database.begin() as session:
            row = (await session.execute(fresh_row)).one_or_none()
            if row is None:
                return None
            body, content_type, fetched_at, touch_due = row
            if touch_due:
                await self._touch(session, key)
        return CachedResponse(
            body=await asyncio.to_thread(gzip.decompress, body),
            content_type=content_type,
            fetched_at=fetched_at,
        )

    async def put(
        self, key: str, response: CachedResponse, /, *, kind: str, ttl_seconds: float
    ) -> None:
        row = insert(SecResponseRow).values(
            key=key,
            kind=kind,
            content_type=response.content_type,
            body=await asyncio.to_thread(gzip.compress, response.body),
            fetched_at=response.fetched_at,
            expires_at=response.fetched_at + timedelta(seconds=ttl_seconds),
            last_used_at=func.now(),
        )
        replace_existing = row.on_conflict_do_update(
            index_elements=[SecResponseRow.key],
            set_={
                column: row.excluded[column]
                for column in ("kind", "content_type", "body", "fetched_at", "expires_at")
            }
            | {"last_used_at": func.now()},
        )
        async with self._database.begin() as session:
            await session.execute(replace_existing)

    async def cull(self) -> None:
        async with self._database.begin() as session:
            await session.execute(
                delete(SecResponseRow).where(SecResponseRow.expires_at <= func.now())
            )
            evicted = await self._evict_least_recently_used(session)
        if evicted:
            _logger.info(
                "Deleted the least recently used SEC answers to keep the cache under its size",
                extra={"evicted": evicted, "max_bytes": self._max_bytes},
            )

    async def _touch(self, session: AsyncSession, key: str) -> None:
        """Moves the row up the eviction order, unless another transaction holds it: a hit
        never waits for a write.
        """
        unlocked = (
            select(SecResponseRow.key)
            .where(SecResponseRow.key == key)
            .with_for_update(skip_locked=True)
        )
        await session.execute(
            update(SecResponseRow)
            .where(SecResponseRow.key.in_(unlocked))
            .values(last_used_at=func.now())
        )

    async def _evict_least_recently_used(self, session: AsyncSession) -> int:
        """Ranks the rows from the most recently used, and deletes each row whose running total
        of sizes is over `max_bytes`. A row is matched on its `last_used_at` too, so one read
        during the cull, and so moved up, stays.
        """
        newest_first = select(
            SecResponseRow.key,
            SecResponseRow.last_used_at,
            # A BIGINT, so a total past the 2 GB an INTEGER holds compares.
            type_coerce(
                func.sum(SecResponseRow.size_bytes).over(
                    order_by=(SecResponseRow.last_used_at.desc(), SecResponseRow.key),
                    rows=(None, 0),
                ),
                BigInteger,
            ).label("running_bytes"),
        ).subquery()
        over_the_size = select(newest_first.c.key, newest_first.c.last_used_at).where(
            newest_first.c.running_bytes > self._max_bytes
        )
        evicted = await session.scalars(
            delete(SecResponseRow)
            .where(tuple_(SecResponseRow.key, SecResponseRow.last_used_at).in_(over_the_size))
            .returning(SecResponseRow.key)
        )
        return len(evicted.all())
