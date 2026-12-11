import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import logging
from typing import ClassVar

from key_value.aio.stores.postgresql import PostgreSQLStore
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from sqlalchemy import delete
from sqlalchemy import func

from swiss_registry_mcp.persistence.database import Database
from swiss_registry_mcp.persistence.database import DatabaseSettings
from swiss_registry_mcp.persistence.database import open_database
from swiss_registry_mcp.persistence.sign_in import KeyValueRow

_logger = logging.getLogger(__name__)
_CULL_EVERY_SECONDS = 60 * 60


class PersistenceSettings(BaseModel):
    """Each store reads its own settings from the environment."""

    database: DatabaseSettings = Field(default_factory=DatabaseSettings)


class Persistence(BaseModel):
    """What the contexts receive: every store the MCP owns, opened once by the server lifespan."""

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    database: Database


async def cull_expired_sign_ins(database: Database) -> None:
    """`PostgreSQLStore` only hides an expired entry when it is read, so its row stays until now."""
    async with database.begin() as session:
        await session.execute(delete(KeyValueRow).where(KeyValueRow.expires_at <= func.now()))


async def _cull_periodically(database: Database, *, every: float) -> None:
    """A failed cull is logged and retried: rows that stay longer cost less than a dead server."""
    while True:
        try:
            await cull_expired_sign_ins(database)
        except Exception:
            _logger.warning("Could not delete the expired sign-ins", exc_info=True)
        await asyncio.sleep(every)


@asynccontextmanager
async def open_persistence(
    settings: PersistenceSettings, sign_in: PostgreSQLStore | None = None
) -> AsyncGenerator[Persistence]:
    """Culls the expired sign-ins while it runs, and closes the sign-in store's pool at the end."""
    culling: asyncio.Task[None] | None = None
    try:
        async with open_database(settings.database) as database:
            if sign_in is not None:
                culling = asyncio.create_task(
                    _cull_periodically(database, every=_CULL_EVERY_SECONDS)
                )
            yield Persistence(database=database)
    finally:
        if culling is not None:
            _ = culling.cancel()
        if sign_in is not None:
            await sign_in.close()
