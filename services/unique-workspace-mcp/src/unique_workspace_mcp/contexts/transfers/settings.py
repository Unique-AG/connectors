from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic import SecretStr
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class TransferSettings(BaseSettings):
    """The links files are uploaded and downloaded through."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("TRANSFER_")

    # Seals the stored links. Every replica needs the same one, and changing
    # it ends every open link.
    link_secret: SecretStr = Field(min_length=32)
    # A client may start a large or late transfer long after it got the link.
    link_ttl_seconds: int = Field(default=4500, ge=60, le=7200)
    max_upload_bytes: int = Field(default=512 * 1024 * 1024, ge=1)
