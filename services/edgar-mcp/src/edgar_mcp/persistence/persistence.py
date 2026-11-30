# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import logging
from typing import ClassVar

from mcp_configs import from_environment
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from sqlalchemy import text

from edgar_mcp.persistence.database import create_database
from edgar_mcp.persistence.database import Database
from edgar_mcp.persistence.database import DatabaseSettings
from edgar_mcp.persistence.database import open_database
from edgar_mcp.persistence.store import PostgresSignInStateTable
from edgar_mcp.persistence.store import SignInStateTable

_logger = logging.getLogger(__name__)


class PersistenceSettings(BaseModel):
    """Each store reads its own settings from the environment."""

    database: DatabaseSettings = Field(default_factory=lambda: from_environment(DatabaseSettings))


class Persistence(BaseModel):
    """Every store the MCP owns, over one `database`. It exists before the server, so `/ready`
    can check it; the server lifespan opens and closes it. `sign_in_state` is the key-value table
    the auth provider's own store writes, kept here so its expired rows are culled.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    database: Database
    sign_in_state: SignInStateTable


def create_persistence(settings: PersistenceSettings) -> Persistence:
    database = create_database(settings.database)
    return Persistence(database=database, sign_in_state=PostgresSignInStateTable(database))


@asynccontextmanager
async def open_persistence(persistence: Persistence) -> AsyncGenerator[None]:
    async with open_database(persistence.database):
        yield


async def database_answers(persistence: Persistence) -> bool:
    """Whether the database answers a query now. A failure is logged, not raised."""
    try:
        async with persistence.database() as session:
            await session.execute(text("select 1"))
    except Exception:
        _logger.warning("The database did not answer the readiness check", exc_info=True)
        return False
    return True


async def cull_expired_entries_periodically(persistence: Persistence, *, every: float) -> None:
    """Deletes the expired entries now and once per `every` seconds after, until cancelled. A
    failed cull is logged and the next run tries again: it runs in the server lifespan's task
    group, where an error that escapes would stop the server over rows that only stay longer.
    """
    while True:
        try:
            await persistence.sign_in_state.cull()
        except Exception:
            _logger.warning("Could not delete the expired sign-in state", exc_info=True)
        await asyncio.sleep(every)
