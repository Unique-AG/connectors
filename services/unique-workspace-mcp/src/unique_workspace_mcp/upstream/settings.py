from typing import ClassVar, Self

from mcp_configs import RetrySettings
from mcp_configs import shared_config
from pydantic import AnyHttpUrl
from pydantic import Field
from pydantic import model_validator
from pydantic import SecretStr
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class UpstreamSettings(BaseSettings):
    """unique-api, called inside the cluster or through Unique's API gateway.

    Inside the cluster the API trusts `x-company-id` and `x-user-id`, so no key is sent. Through
    the gateway, `app_id` and `api_key` name an app key of the company, which the gateway checks.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("UPSTREAM_")

    # In the cluster, unique-api's URL without a path. Through the gateway,
    # https://<api host>/public/chat.
    api_url: AnyHttpUrl
    app_id: str | None = Field(default=None, min_length=1)
    api_key: SecretStr | None = Field(default=None, min_length=1)
    # Unique answers an upload with a write URL on its public host. Set this to the ingestion
    # service's own upload URL when the pod cannot reach that host.
    upload_url: AnyHttpUrl | None = None
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    # Between two chunks of a file, not for the whole transfer.
    transfer_timeout_seconds: float = Field(default=120, gt=0, le=600)
    # Read from UPSTREAM_RETRY_*, with the defaults every MCP shares.
    retry: RetrySettings = Field(default_factory=RetrySettings)

    @model_validator(mode="after")
    def _gateway_key(self) -> Self:
        if (self.app_id is None) != (self.api_key is None):
            raise ValueError("Set UPSTREAM_APP_ID and UPSTREAM_API_KEY together, or neither")
        if self.api_key is not None and self.api_url.scheme != "https":
            raise ValueError("UPSTREAM_API_KEY is only sent over https")
        return self
