# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from typing import ClassVar

from mcp_configs import RetrySettings
from mcp_configs import shared_config
from pydantic import AnyHttpUrl
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class UpstreamSettings(BaseSettings):
    """unique-api, reached inside the cluster.

    The API trusts `x-company-id` and `x-user-id` from inside the cluster, so no key is sent. It
    rejects a request that carries `x-service-id` on its space routes.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("UPSTREAM_")

    # unique-api's in-cluster URL, without a path: the spec's paths start at its root.
    api_url: AnyHttpUrl
    company_id: str = Field(min_length=1)
    # Needs the space's USE access and the chat.chat.basic role in that company.
    user_id: str = Field(min_length=1)
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    # Read from UPSTREAM_RETRY_*, with the defaults every MCP shares.
    retry: RetrySettings = Field(default_factory=RetrySettings)
