from typing import ClassVar

from mcp_configs import RetrySettings
from mcp_configs import shared_config
from pydantic import AnyHttpUrl
from pydantic import BaseModel
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class ZefixRetrySettings(RetrySettings):
    """The retries every MCP shares, read from ZEFIX_RETRY_*."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("ZEFIX_RETRY_")


class ShabRetrySettings(RetrySettings):
    """The retries every MCP shares, read from SHAB_RETRY_*."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("SHAB_RETRY_")


class ZefixSettings(BaseSettings):
    """The public Zefix API, which the zefix.ch website calls. It takes no credentials."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("ZEFIX_")

    api_url: AnyHttpUrl = AnyHttpUrl("https://www.zefix.ch/ZefixREST/api/v1")
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    total_timeout_seconds: float = Field(
        default=45, gt=0, le=600, description="The most one request may take, retries included."
    )
    retry: RetrySettings = Field(default_factory=ZefixRetrySettings)


class ShabSettings(BaseSettings):
    """The public API of the Swiss Official Gazette of Commerce (SHAB). It takes no credentials."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("SHAB_")

    api_url: AnyHttpUrl = AnyHttpUrl("https://amtsblattportal.ch/api/v1")
    archive_api_url: AnyHttpUrl = Field(
        default=AnyHttpUrl("https://www.shab.ch/api/v1"),
        description="The archive of the notices from 2002 to August 2018, as PDFs.",
    )
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    total_timeout_seconds: float = Field(
        default=45, gt=0, le=600, description="The most one request may take, retries included."
    )
    retry: RetrySettings = Field(default_factory=ShabRetrySettings)


class UpstreamSettings(BaseModel):
    zefix: ZefixSettings = Field(default_factory=ZefixSettings)
    shab: ShabSettings = Field(default_factory=ShabSettings)
