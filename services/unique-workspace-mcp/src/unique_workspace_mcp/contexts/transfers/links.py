import base64
from datetime import datetime
from datetime import timedelta
from datetime import UTC
import hashlib
import hmac
import secrets
from typing import Annotated, Literal

from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken
from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter
from sqlalchemy import ColumnElement
from sqlalchemy import delete
from sqlalchemy import select

from unique_workspace_mcp.contexts.transfers.settings import TransferSettings
from unique_workspace_mcp.persistence import Database
from unique_workspace_mcp.persistence import TransferLinkRow
from unique_workspace_mcp.upstream import UniqueUser


class Links:
    """Issues transfer links and says what each is for.

    A link is only a random key. Its ticket, with the user's sign-in, stays in the database until
    the link is used or expires, sealed with that key and the server's secret, so neither the link
    nor the database gives the sign-in away. Whoever holds the link acts as the user once, on that
    one file only.
    """

    def __init__(self, settings: TransferSettings, database: Database, *, base_url: str) -> None:
        self._secret: bytes = settings.link_secret.get_secret_value().encode()
        self._database: Database = database
        self._base_url: str = base_url.rstrip("/")
        self._ttl: timedelta = timedelta(seconds=settings.link_ttl_seconds)
        self.max_upload_bytes: int = settings.max_upload_bytes

    async def issue(self, ticket: UploadTicket | DownloadTicket) -> Link:
        key = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        row = TransferLinkRow(
            key_hash=_hash(key),
            sealed=self._cipher(key).encrypt(ticket.model_dump_json().encode()),
            expires_at=now + self._ttl,
        )
        async with self._database.begin() as session:
            _ = await session.execute(
                delete(TransferLinkRow).where(TransferLinkRow.expires_at <= now)
            )
            session.add(row)
        return Link(url=f"{self._base_url}/files/{key}", expires_at=now + self._ttl)

    async def look_up(self, key: str) -> UploadTicket | DownloadTicket:
        """What the link is for, without using it up."""
        async with self._database() as session:
            sealed = await session.scalar(select(TransferLinkRow.sealed).where(*_valid(key)))
        return self._opened(key, sealed)

    async def use(self, key: str) -> UploadTicket | DownloadTicket:
        """Of two requests with the same link, on any replica, only one gets the ticket."""
        async with self._database.begin() as session:
            sealed = await session.scalar(
                delete(TransferLinkRow).where(*_valid(key)).returning(TransferLinkRow.sealed)
            )
        return self._opened(key, sealed)

    def _opened(self, key: str, sealed: bytes | None) -> UploadTicket | DownloadTicket:
        if sealed is None:
            raise ExpiredLinkError
        try:
            return _TICKET.validate_json(self._cipher(key).decrypt(sealed))
        # Sealed with an earlier secret, or by an earlier version.
        except (InvalidToken, ValueError) as error:
            raise ExpiredLinkError from error

    def _cipher(self, key: str) -> Fernet:
        digest = hmac.digest(self._secret, key.encode(), "sha256")
        return Fernet(base64.urlsafe_b64encode(digest))


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _valid(key: str) -> tuple[ColumnElement[bool], ...]:
    return TransferLinkRow.key_hash == _hash(key), TransferLinkRow.expires_at > datetime.now(UTC)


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
    """The link is not one of ours, already used, or no longer valid."""


_TICKET: TypeAdapter[UploadTicket | DownloadTicket] = TypeAdapter(
    Annotated[UploadTicket | DownloadTicket, Field(discriminator="kind")]
)
