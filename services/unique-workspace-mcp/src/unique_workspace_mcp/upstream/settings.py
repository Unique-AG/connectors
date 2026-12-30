from typing import ClassVar, Self

from mcp_configs import RetrySettings
from mcp_configs import shared_config
from pydantic import AnyHttpUrl
from pydantic import Field
from pydantic import model_validator
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class UpstreamSettings(BaseSettings):
    """unique-api of one environment. No key is sent, and any company can be served.

    Inside the environment's cluster it trusts `x-company-id` and `x-user-id`. From elsewhere it is
    reached through the environment's gateway, which takes both from the user's access token.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("UPSTREAM_")

    api_url: AnyHttpUrl
    # Sends the user's Zitadel access token, for `api_url` at the gateway. The sign-in application
    # must issue its access tokens as JWT.
    send_access_token: bool = False
    # Unique answers an upload with a write URL on its public host. Set this to the ingestion
    # service's own upload URL when the pod cannot reach that host. Over http://, the file and its
    # upload key are only as private as the network in between, as with `api_url`.
    upload_url: AnyHttpUrl | None = None
    # Unique's web app, e.g. https://next.unique.app. With it, a search result links to its file.
    app_url: AnyHttpUrl | None = None
    # The GraphQL endpoints of Unique's user management and feature flags. unique-api does not say
    # whether memory is switched on, so the memory tools refuse without both.
    user_settings_url: AnyHttpUrl | None = None
    feature_flags_url: AnyHttpUrl | None = None
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    # Between two chunks of a file, not for the whole transfer.
    transfer_timeout_seconds: float = Field(default=120, gt=0, le=600)
    # Read from UPSTREAM_RETRY_*, with the defaults every MCP shares.
    retry: RetrySettings = Field(default_factory=RetrySettings)

    @model_validator(mode="after")
    def _keeps_the_token_private(self) -> Self:
        with_token = {
            "UPSTREAM_API_URL": self.api_url,
            "UPSTREAM_USER_SETTINGS_URL": self.user_settings_url,
            "UPSTREAM_FEATURE_FLAGS_URL": self.feature_flags_url,
        }
        for name, url in with_token.items():
            if self.send_access_token and url is not None and url.scheme != "https":
                raise ValueError(f"UPSTREAM_SEND_ACCESS_TOKEN needs an https:// {name}")
        return self
