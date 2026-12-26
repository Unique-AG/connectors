from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import ClassVar

from mcp_configs import from_environment
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from sqlalchemy import make_url

from referrals_mcp.persistence.credit_store import CreditStore
from referrals_mcp.persistence.database import Database
from referrals_mcp.persistence.database import DatabaseSettings
from referrals_mcp.persistence.database import open_database
from referrals_mcp.persistence.job_store import JobStore


class PersistenceSettings(BaseModel):
    """Each store reads its own settings from the environment."""

    database: DatabaseSettings = Field(default_factory=lambda: from_environment(DatabaseSettings))

    def passwords(self) -> tuple[str, ...]:
        """The password in the database URL, decoded, which DB_PASSWORD may have set."""
        password = make_url(self.database.connection_url).password
        return () if password is None else (password,)


class Persistence(BaseModel):
    """What the contexts receive: every store the MCP owns, opened once by the server lifespan."""

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    database: Database
    job_store: JobStore
    credit_store: CreditStore


@asynccontextmanager
async def open_persistence(settings: PersistenceSettings) -> AsyncGenerator[Persistence]:
    async with open_database(settings.database) as database:
        yield Persistence(
            database=database, job_store=JobStore(database), credit_store=CreditStore(database)
        )
