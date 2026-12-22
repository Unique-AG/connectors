# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

from typing import ClassVar

from mcp_configs import RetrySettings
from mcp_configs import shared_config
from pydantic import AnyHttpUrl
from pydantic import Field
from pydantic import field_validator
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})


class UpstreamSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("UPSTREAM_")

    # Morningstar's API host for the region the deployment serves, which issues the tokens:
    # https://www.us-api.morningstar.com for the Americas, https://www.apac-api.morningstar.com
    # for APAC.
    api_url: AnyHttpUrl = AnyHttpUrl("https://www.emea-api.morningstar.com")
    mcp_url: AnyHttpUrl = AnyHttpUrl("https://mcp.morningstar.com/mcp")
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    # Read from UPSTREAM_RETRY_*, with the defaults every MCP shares.
    retry: RetrySettings = Field(default_factory=RetrySettings)

    @field_validator("api_url", "mcp_url")
    @classmethod
    def _https_beyond_loopback(cls, url: AnyHttpUrl) -> AnyHttpUrl:
        """Users' passwords and tokens go to these URLs, so only a server on this machine, such
        as one a test starts, may be plain http. The error leaves the URL out: it may hold
        credentials.
        """
        if url.scheme != "https" and (url.host or "") not in _LOOPBACK_HOSTS:
            raise ValueError("must be https, unless its host is localhost, 127.0.0.1 or [::1]")
        return url
