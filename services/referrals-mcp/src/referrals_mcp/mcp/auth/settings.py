from enum import StrEnum
from typing import Annotated, ClassVar, Literal

from mcp_configs import shared_config
from pydantic import AnyUrl
from pydantic import Field
from pydantic import Secret
from pydantic import SecretStr
from pydantic import StringConstraints
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict

# Basic auth form-encodes the id and secret first. These characters are the same encoded, so the
# server compares them as sent.
_UNRESERVED = r"^[A-Za-z0-9._~-]+$"


class AuthMode(StrEnum):
    CLIENT = "client"
    # Only for a server on loopback, which `run_server` keeps a server without auth to.
    NONE = "none"


class AuthSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("MCP_AUTH_")

    mode: AuthMode = AuthMode.CLIENT


class ClientAuthSettings(BaseSettings):
    """The one client allowed in, registered by hand in the caller's MCP client (no DCR).

    The id is not a secret: the chart sets it. The secret and the signing key come from the
    service's Terraform module, through the deployment's secrets.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("MCP_AUTH_")

    client_id: str = Field(min_length=1, pattern=_UNRESERVED)
    client_secret: Secret[Annotated[str, StringConstraints(min_length=32, pattern=_UNRESERVED)]]
    # The caller's OAuth callback URLs, a JSON list. A sign-in is only sent to one of these.
    redirect_uris: list[AnyUrl] = Field(min_length=1)
    # How the client sends its secret to /token. The Unique MCP Hub sends Basic auth.
    token_endpoint_auth_method: Literal["client_secret_basic", "client_secret_post"] = (
        "client_secret_basic"
    )
    # Signs the tokens. Changing it ends every session, and the client has to connect again.
    token_signing_key: SecretStr = Field(min_length=32)
    access_token_minutes: int = Field(default=60, ge=1)
    refresh_token_days: int = Field(default=30, ge=1)
