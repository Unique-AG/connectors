"""A job's id is its whole state, sealed: the request, for a restart, and the chat it runs in.

The space keeps everything else in that chat, so the server holds no job's state. Fernet
encrypts and authenticates the id: a caller can neither read the person's name in it nor forge
one for a chat of another job. A network's id is sealed the same way, so a caller cannot point
the tools that read the network at any other file. Both carry the pool user the job's Unique
calls go as, and the key of the OAuth client it was started for, which no other client's id
opens.
"""

import base64
from collections.abc import Callable
from datetime import timedelta
import hashlib
import hmac
import time
from typing import Annotated, ClassVar

from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import ValidationError

from referrals_mcp.contexts.networks import GetNetwork
from referrals_mcp.contexts.networks import NetworkSource
from referrals_mcp.contexts.networks import ResearchLead
from referrals_mcp.contexts.networks import ResearchNetwork

# A handle is refused this long after the request it comes from was first made, however often it
# was sealed again since, so a forgotten one cannot start a run, or open a network, days later.
_HANDLE_TTL = timedelta(hours=24)
_LABEL = b"referrals-mcp job handles"
_CLIENT_LABEL = b"referrals-mcp client keys\x1f"


def handle_key(secret: str) -> bytes:
    """The Fernet key derived from a server secret of at least 32 characters, under a label of
    its own, so the handles share no key with what else the secret signs.
    """
    return base64.urlsafe_b64encode(hmac.digest(secret.encode(), _LABEL, hashlib.sha256))


class Handles:
    """Seals a job's state into its job id, and a network's source into its network id. Each
    model forbids the other's fields, so one kind of id never opens as the other.
    """

    def __init__(self, key: bytes, clock: Callable[[], float] = time.time) -> None:
        self._key: bytes = key
        self._fernet: Fernet = Fernet(key)
        self._clock: Callable[[], float] = clock

    def client_key(self, client_id: str) -> str:
        """The opaque key of an OAuth client, which the leases and the ids store in its place."""
        return hmac.digest(self._key, _CLIENT_LABEL + client_id.encode(), hashlib.sha256).hex()

    def seal(self, sealed: JobState | NetworkSource) -> str:
        return self._fernet.encrypt(sealed.model_dump_json().encode()).decode()

    def open(self, job_id: str, *, client_key: str) -> JobState | None:
        """The state sealed in `job_id`, or None for an id this server did not seal for the
        client `client_key`, sealed with another key, or whose request was first made more than
        a day ago.
        """
        return self._open(job_id, JobState, client_key=client_key)

    def open_network(
        self, network_id: str, *, client_key: str, any_age: bool = False
    ) -> NetworkSource | None:
        """The source sealed in `network_id`, or None as `open` gives it; with `any_age` also once
        it is more than a day old.
        """
        return self._open(network_id, NetworkSource, client_key=client_key, any_age=any_age)

    def expires_at(self, issued_at: float) -> float:
        """When a handle of a request first made at `issued_at` stops opening."""
        return issued_at + _HANDLE_TTL.total_seconds()

    def _open[T: JobState | NetworkSource](
        self, handle: str, model: type[T], *, client_key: str, any_age: bool = False
    ) -> T | None:
        ttl = None if any_age else int(_HANDLE_TTL.total_seconds())
        try:
            opened = model.model_validate_json(self._fernet.decrypt(handle, ttl=ttl))
        except InvalidToken, ValidationError:
            return None
        if not hmac.compare_digest(opened.client_key, client_key):
            return None
        return opened if ttl is None or self._clock() <= self.expires_at(opened.issued_at) else None


type JobRequest = Annotated[
    ResearchNetwork | GetNetwork | ResearchLead, Field(discriminator="kind")
]


class JobState(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    request: JobRequest
    chat_id: str
    # The pool user the chat belongs to, and the opaque key of the OAuth client it runs for.
    user_id: str
    client_key: str
    # Seconds since the epoch: the next call may come to another process.
    started_at: float
    # When the request this job comes from was first made, kept through restarts and handed on
    # to the network it finds; the handle's age counts from it.
    issued_at: float
    # The request was made again after the chat of an earlier run was gone.
    restarted: bool = False
