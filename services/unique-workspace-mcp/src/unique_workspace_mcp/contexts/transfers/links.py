import base64
from datetime import datetime
from datetime import timedelta
from datetime import UTC
import hashlib
from typing import Annotated, Literal

from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken
from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.transfers.settings import TransferSettings
from unique_workspace_mcp.upstream import UniqueUser


class Links:
    """Issues and opens the tickets a transfer link carries.

    A ticket is the whole state of its link, encrypted, so any replica can serve it and nothing is
    stored. Whoever holds the link acts as the user until it expires, on that one file only.
    """

    def __init__(self, settings: TransferSettings, *, base_url: str) -> None:
        secret = settings.link_secret.get_secret_value().encode()
        self._cipher: Fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret).digest()))
        self._base_url: str = base_url.rstrip("/")
        self.ttl_seconds: int = settings.link_ttl_seconds
        self.max_upload_bytes: int = settings.max_upload_bytes

    def issue(self, ticket: UploadTicket | DownloadTicket) -> Link:
        sealed = self._cipher.encrypt(ticket.model_dump_json().encode()).decode()
        return Link(
            url=f"{self._base_url}/files/{sealed}",
            expires_at=datetime.now(UTC) + timedelta(seconds=self.ttl_seconds),
        )

    def open(self, sealed: str) -> UploadTicket | DownloadTicket:
        try:
            return _TICKET.validate_json(self._cipher.decrypt(sealed, ttl=self.ttl_seconds))
        # A ValueError when the ticket is not ASCII, or not one of these models.
        except (InvalidToken, ValueError) as error:
            raise ExpiredLinkError from error


class UploadTicket(BaseModel):
    kind: Literal["upload"] = "upload"
    user: UniqueUser
    path: str
    # The folder at the path when the link was made. Another there now can have other readers.
    folder_id: str
    mime_type: str | None
    # The id of the one file it may replace: the one there when the user agreed to that.
    replaces: str | None


class DownloadTicket(BaseModel):
    kind: Literal["download"] = "download"
    user: UniqueUser
    content_id: str


class Link(BaseModel):
    url: str
    expires_at: datetime


class ExpiredLinkError(Exception):
    """The link is not one of ours, or no longer valid."""


_TICKET: TypeAdapter[UploadTicket | DownloadTicket] = TypeAdapter(
    Annotated[UploadTicket | DownloadTicket, Field(discriminator="kind")]
)
