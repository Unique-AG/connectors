from typing import Annotated, ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic import field_validator
from pydantic_settings import BaseSettings
from pydantic_settings import NoDecode
from pydantic_settings import SettingsConfigDict

CORE_TOOLS = frozenset(
    {
        "find_company",
        "list_filings",
        "find_metrics",
        "get_financials",
        "get_filing",
    }
)


class ToolsSettings(BaseSettings):
    """Which tools the server registers. A tool left out is never listed to a client, so an
    environment enables each tool once its checks pass there, without a release.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("MCP_")

    # MCP_TOOLS, comma-separated: find_company,list_filings
    tools: Annotated[frozenset[str], NoDecode] = Field(default=CORE_TOOLS)

    @field_validator("tools", mode="before")
    @classmethod
    def _split_commas(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(name.strip() for name in value.split(",") if name.strip())
        return value
