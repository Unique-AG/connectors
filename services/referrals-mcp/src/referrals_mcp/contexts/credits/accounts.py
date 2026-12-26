"""How a client id becomes an account that does not name it, and how a client that signs itself
up gets a secret nobody stores.
"""

import base64
import hashlib
import hmac
import secrets
from typing import ClassVar

from pydantic import BaseModel
from pydantic import ConfigDict

_ACCOUNT_LABEL = b"referrals-mcp credit accounts\x1f"
_SECRET_LABEL = b"referrals-mcp client secrets\x1f"
_SESSION_LABEL = b"referrals-mcp credit page sessions"


class NewClient(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    client_id: str
    client_secret: str


class AccountKeys:
    """Everything here is an HMAC under one server secret, so the database, which holds only
    account keys, leads to no client id, and nothing in it opens an account.
    """

    def __init__(self, secret: str) -> None:
        self._secret: bytes = secret.encode()

    def account_key(self, client_id: str) -> str:
        return self._digest(_ACCOUNT_LABEL + client_id.encode()).hex()

    def client_secret(self, client_id: str) -> str:
        """The secret of the self-registered client `client_id`, worked out again each time."""
        return _text(self._digest(_SECRET_LABEL + client_id.encode()))

    def new_client(self) -> NewClient:
        client_id = f"ref-{_text(secrets.token_bytes(18))}"
        return NewClient(client_id=client_id, client_secret=self.client_secret(client_id))

    @property
    def session_key(self) -> bytes:
        """The Fernet key that seals the credits page's session cookies."""
        return base64.urlsafe_b64encode(self._digest(_SESSION_LABEL))

    def _digest(self, message: bytes) -> bytes:
        return hmac.digest(self._secret, message, hashlib.sha256)


def _text(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")
