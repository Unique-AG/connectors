"""The cache of the SEC's answers, gzipped, in a table of its own so each answer carries its size
and when it was last read, and the cull can keep the cache under a size by deleting the least
recently used ones. A filing never changes, so most answers live until the cull evicts them.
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

from edgar_mcp.persistence.database import Database
from edgar_mcp.persistence.models import SecResponseRow
from edgar_mcp.shared import CachedResponse

_logger = logging.getLogger(__name__)
# A read moves an answer in the eviction order at most once this often, so a hit rarely writes.
_TOUCH_AFTER = timedelta(minutes=1)


class ResponseCacheSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("RESPONSE_CACHE_")

    # Past this size of gzipped bodies, each cull deletes the least recently read answers.
    max_bytes: int = Field(default=4_000_000_000, ge=1)


class PostgresResponseCache:
    """`ResponseCache` over `sec_response_cache`, with the cull the server lifespan runs."""

    def __init__(self, database: Database, settings: ResponseCacheSettings) -> None:
        self._database: Database = database
        self._max_bytes: int = settings.max_bytes

    async def get(self, key: str, /) -> CachedResponse | None:
        hit = select(
            SecResponseRow.body,
            SecResponseRow.content_type,
            SecResponseRow.fetched_at,
            SecResponseRow.last_used_at < func.now() - _TOUCH_AFTER,
        ).where(SecResponseRow.key == key, SecResponseRow.expires_at > func.now())
        async with self._database.begin() as session:
            row = (await session.execute(hit)).one_or_none()
            if row is None:
                return None
            body, content_type, fetched_at, stale = row
            if stale:
                # Skips a row another transaction holds, so a hit never waits.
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
        upsert = row.on_conflict_do_update(
            index_elements=[SecResponseRow.key],
            set_={
                column: row.excluded[column]
                for column in ("kind", "content_type", "body", "fetched_at", "expires_at")
            }
            | {"last_used_at": func.now()},
        )
        async with self._database.begin() as session:
            await session.execute(upsert)

    async def cull(self) -> None:
        """Deletes the expired answers, then the least recently used until the bodies left come
        to at most the cache's size. A row read meanwhile has a newer `last_used_at` and stays.
        """
        ranked = select(
            SecResponseRow.key,
            SecResponseRow.last_used_at,
            # A BIGINT, so a size past the 2 GB an INTEGER holds compares.
            type_coerce(
                func.sum(SecResponseRow.size_bytes).over(
                    order_by=(SecResponseRow.last_used_at.desc(), SecResponseRow.key),
                    rows=(None, 0),
                ),
                BigInteger,
            ).label("kept_bytes"),
        ).subquery()
        evict = (
            delete(SecResponseRow)
            .where(
                tuple_(SecResponseRow.key, SecResponseRow.last_used_at).in_(
                    select(ranked.c.key, ranked.c.last_used_at).where(
                        ranked.c.kept_bytes > self._max_bytes
                    )
                )
            )
            .returning(SecResponseRow.key)
        )
        async with self._database.begin() as session:
            await session.execute(
                delete(SecResponseRow).where(SecResponseRow.expires_at <= func.now())
            )
            evicted = len((await session.scalars(evict)).all())
        if evicted:
            _logger.info(
                "Deleted the least recently used SEC answers to keep the cache under its size",
                extra={"evicted": evicted, "max_bytes": self._max_bytes},
            )
