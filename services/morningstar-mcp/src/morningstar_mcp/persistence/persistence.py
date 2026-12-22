# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import ClassVar

from mcp_configs import from_environment
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from morningstar_mcp.persistence.auth import AuthStoreSettings
from morningstar_mcp.persistence.auth import SqlAuthStore
from morningstar_mcp.persistence.database import Database
from morningstar_mcp.persistence.database import DatabaseSettings
from morningstar_mcp.persistence.database import open_database
from morningstar_mcp.shared import AuthStore


class PersistenceSettings(BaseModel):
    """Each store reads its own settings from the environment."""

    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    auth: AuthStoreSettings = Field(default_factory=lambda: from_environment(AuthStoreSettings))


class Persistence(BaseModel):
    """What the contexts receive: every store the MCP owns, opened once by the server lifespan."""

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    database: Database
    # What the sign-in keeps, in `database`.
    auth: AuthStore


@asynccontextmanager
async def open_persistence(settings: PersistenceSettings) -> AsyncGenerator[Persistence]:
    async with (
        open_database(settings.database) as database,
    ):
        yield Persistence(database=database, auth=SqlAuthStore(database, settings.auth))
