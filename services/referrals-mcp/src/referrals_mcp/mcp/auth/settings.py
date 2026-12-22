from enum import StrEnum
from typing import Annotated, ClassVar, Self

from mcp_configs import shared_config
from pydantic import AnyUrl
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator
from pydantic import Secret
from pydantic import SecretStr
from pydantic import StringConstraints
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict

from referrals_mcp.shared import has_duplicates

# Basic auth form-encodes the id and secret first. These characters are the same encoded, so the
# server compares them as sent.
_UNRESERVED = r"^[A-Za-z0-9._~-]+$"
type _ClientSecret = Secret[Annotated[str, StringConstraints(min_length=32, pattern=_UNRESERVED)]]


class AuthMode(StrEnum):
    CLIENT = "client"
    # Only for a server on loopback, which `run_server` keeps a server without auth to.
    NONE = "none"


class AuthSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("MCP_AUTH_")

    mode: AuthMode = AuthMode.CLIENT


class RegisteredClient(BaseModel):
    """One company's OAuth client, registered by hand in its MCP client (no DCR). The id is not a
    secret: the chart sets it.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1, pattern=_UNRESERVED)
    # Neutral, such as client-01: it names the client's secret in Key Vault and the environment.
    alias: str = Field(pattern=r"^[a-z0-9-]+$")
    # How many researches the client may run at once.
    max_running_jobs: int = Field(default=10, ge=1)

    @property
    def secret_key(self) -> str:
        """The client's key in `client_secret`: MCP_AUTH_CLIENT_SECRET__<ALIAS> lower-cased,
        with - as _.
        """
        return self.alias.replace("-", "_")


class ClientAuthSettings(BaseSettings):
    """The OAuth clients allowed in, one per company, and what they share: the callback URLs and
    the key that signs every client's tokens.

    `clients` is MCP_AUTH_CLIENTS, a JSON list of `{id, alias, max_running_jobs}`. Each client's
    secret is MCP_AUTH_CLIENT_SECRET__<ALIAS>, upper-cased with - as _, which the chart fills from
    the client's Key Vault secret. The signing key comes from the service's Terraform module,
    through the deployment's secrets.
    """

    model_config: ClassVar[SettingsConfigDict] = {
        **shared_config("MCP_AUTH_"),
        # MCP_AUTH_CLIENT_SECRET__<ALIAS> is split once, so an alias's own `__` stays in its key.
        "env_nested_delimiter": "__",
        "env_nested_max_split": 1,
    }

    clients: list[RegisteredClient] = Field(min_length=1)
    # By `RegisteredClient.secret_key`.
    client_secret: dict[str, _ClientSecret] = Field(default_factory=dict)
    # The callers' OAuth callback URLs, a JSON list. A sign-in is only sent to one of these.
    redirect_uris: list[AnyUrl] = Field(min_length=1)
    # Signs the tokens. Changing it ends every session, and the clients have to connect again.
    token_signing_key: SecretStr = Field(min_length=32)
    access_token_minutes: int = Field(default=60, ge=1)
    refresh_token_days: int = Field(default=30, ge=1)

    @model_validator(mode="after")
    def _distinct_clients(self) -> Self:
        for field in ("id", "alias"):
            if has_duplicates(getattr(client, field) for client in self.clients):
                raise ValueError(f"MCP_AUTH_CLIENTS names a client {field} more than once")
        return self

    @model_validator(mode="after")
    def _every_secret(self) -> Self:
        for client in self.clients:
            if client.secret_key not in self.client_secret:
                raise ValueError(f"MCP_AUTH_CLIENT_SECRET__{client.secret_key.upper()} is not set")
        return self

    def secret(self, client: RegisteredClient) -> str:
        return self.client_secret[client.secret_key].get_secret_value()

    def max_running_jobs(self) -> dict[str, int]:
        """Each client's cap on the researches it runs at once, by client id."""
        return {client.id: client.max_running_jobs for client in self.clients}
