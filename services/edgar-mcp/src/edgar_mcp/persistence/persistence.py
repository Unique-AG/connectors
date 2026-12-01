# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import logging
from typing import ClassVar, Protocol, runtime_checkable

from mcp_configs import from_environment
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from sqlalchemy import text

from edgar_mcp.persistence.company_facts import CompanyFactsStore
from edgar_mcp.persistence.company_facts import PostgresCompanyFactsStore
from edgar_mcp.persistence.database import create_database
from edgar_mcp.persistence.database import Database
from edgar_mcp.persistence.database import DatabaseSettings
from edgar_mcp.persistence.database import open_database
from edgar_mcp.persistence.pacer import PacerSettings
from edgar_mcp.persistence.pacer import PostgresPacer
from edgar_mcp.persistence.response_cache import PostgresResponseCache
from edgar_mcp.persistence.response_cache import ResponseCacheSettings
from edgar_mcp.persistence.store import PostgresSignInStateTable
from edgar_mcp.persistence.store import SignInStateTable
from edgar_mcp.shared import RequestPacer
from edgar_mcp.shared import ResponseCache

_logger = logging.getLogger(__name__)


class PersistenceSettings(BaseModel):
    """Each store reads its own settings from the environment."""

    database: DatabaseSettings = Field(default_factory=lambda: from_environment(DatabaseSettings))
    response_cache: ResponseCacheSettings = Field(default_factory=ResponseCacheSettings)
    pacer: PacerSettings = Field(default_factory=PacerSettings)


@runtime_checkable
class ResponseCacheStore(ResponseCache, Protocol):
    async def cull(self) -> None:
        """Deletes the expired answers, then the least recently used past the cache's size."""
        ...


class Persistence(BaseModel):
    """Every store the MCP owns, over one `database`. It exists before the server, since the SEC
    client caches in it and paces by it; the server lifespan opens and closes it.
    `sign_in_state` is the key-value table the auth provider's own store writes, kept here so its
    expired rows are culled.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    database: Database
    sign_in_state: SignInStateTable
    response_cache: ResponseCacheStore
    pacer: RequestPacer
    company_facts: CompanyFactsStore


def create_persistence(settings: PersistenceSettings) -> Persistence:
    database = create_database(settings.database)
    return Persistence(
        database=database,
        sign_in_state=PostgresSignInStateTable(database),
        response_cache=PostgresResponseCache(database, settings.response_cache),
        pacer=PostgresPacer(database, settings.pacer),
        company_facts=PostgresCompanyFactsStore(database),
    )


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
        try:
            await persistence.response_cache.cull()
        except Exception:
            _logger.warning("Could not cull the cache of SEC answers", exc_info=True)
        await asyncio.sleep(every)
