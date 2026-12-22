# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from typing import Annotated, ClassVar, Self

from mcp_configs import RetrySettings
from mcp_configs import shared_config
from pydantic import AnyHttpUrl
from pydantic import Field
from pydantic import model_validator
from pydantic import SecretStr
from pydantic import StringConstraints
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict

from referrals_mcp.shared import has_duplicates


class UpstreamSettings(BaseSettings):
    """unique-api, called inside the cluster or through Unique's API gateway.

    Inside the cluster the API trusts `x-company-id` and `x-user-id`, so no key is sent. Through
    the gateway, `app_id` and `api_key` name an app key of the company, which the gateway checks.
    Never `x-service-id`: the space routes refuse it.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("UPSTREAM_")

    # In the cluster, unique-api's URL without a path. Through the gateway,
    # https://<api host>/public/chat.
    api_url: AnyHttpUrl
    company_id: str = Field(min_length=1)
    # The pool of users the jobs run as, a JSON list. Unique runs each user's chats in one
    # sandbox pod, so more users spread the load. Each needs the space's USE access, the
    # chat.chat.basic role and read access to the result files in that company.
    user_ids: list[Annotated[str, StringConstraints(min_length=1)]] = Field(min_length=1)
    app_id: str | None = Field(default=None, min_length=1)
    api_key: SecretStr | None = Field(default=None, min_length=1)
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    # Read from UPSTREAM_RETRY_*, with the defaults every MCP shares.
    retry: RetrySettings = Field(default_factory=RetrySettings)

    @model_validator(mode="after")
    def _distinct_users(self) -> Self:
        if has_duplicates(self.user_ids):
            raise ValueError("UPSTREAM_USER_IDS names a user more than once")
        return self

    @model_validator(mode="after")
    def _gateway_key(self) -> Self:
        if (self.app_id is None) != (self.api_key is None):
            raise ValueError("Set UPSTREAM_APP_ID and UPSTREAM_API_KEY together, or neither")
        if self.api_key is not None and self.api_url.scheme != "https":
            raise ValueError("UPSTREAM_API_KEY is only sent over https")
        return self
