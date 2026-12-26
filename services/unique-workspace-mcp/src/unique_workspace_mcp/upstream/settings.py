from typing import ClassVar

from mcp_configs import RetrySettings
from mcp_configs import shared_config
from pydantic import AnyHttpUrl
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class UpstreamSettings(BaseSettings):
    """unique-api, called inside the cluster of the environment this service is deployed to.

    It trusts `x-company-id` and `x-user-id`, so no key is sent and any company can be served.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("UPSTREAM_")

    api_url: AnyHttpUrl
    # Unique answers an upload with a write URL on its public host. Set this to the ingestion
    # service's own upload URL when the pod cannot reach that host. Over http://, the file and its
    # upload key are only as private as the network in between, as with `api_url`.
    upload_url: AnyHttpUrl | None = None
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    # Between two chunks of a file, not for the whole transfer.
    transfer_timeout_seconds: float = Field(default=120, gt=0, le=600)
    # Read from UPSTREAM_RETRY_*, with the defaults every MCP shares.
    retry: RetrySettings = Field(default_factory=RetrySettings)
