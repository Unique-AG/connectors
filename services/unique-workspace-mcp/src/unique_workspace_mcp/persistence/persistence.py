# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import ClassVar

import httpx2
from key_value.aio.stores.postgresql import PostgreSQLStore
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from unique_workspace_mcp.persistence.database import Database
from unique_workspace_mcp.persistence.database import DatabaseSettings
from unique_workspace_mcp.persistence.database import open_database


class PersistenceSettings(BaseModel):
    """Each store reads its own settings from the environment."""

    database: DatabaseSettings = Field(default_factory=DatabaseSettings)

    def passwords(self) -> tuple[str, ...]:
        password = httpx2.URL(self.database.connection_url).password
        return (password,) if password else ()


class Persistence(BaseModel):
    """What the contexts receive: every store the MCP owns, opened once by the server lifespan."""

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    database: Database


@asynccontextmanager
async def open_persistence(
    settings: PersistenceSettings, sign_in: PostgreSQLStore | None = None
) -> AsyncGenerator[Persistence]:
    """Closes the sign-in store's pool, if it opened one, when the server stops."""
    try:
        async with (
            open_database(settings.database) as database,
        ):
            yield Persistence(database=database)
    finally:
        if sign_in is not None:
            await sign_in.close()
