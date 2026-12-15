"""A job's id is its whole state, sealed: the request, for a restart, and the chat it runs in.

The space keeps everything else in that chat, so the server holds nothing between calls. Fernet
encrypts and authenticates the id: a caller can neither read the person's name in it nor forge
one for a chat of another job.
"""

import base64
from datetime import timedelta
import hashlib
import hmac
from typing import Annotated, ClassVar, Literal

from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import ValidationError

from referrals_mcp.contexts.networks import GetNetwork
from referrals_mcp.contexts.networks import ResearchLead
from referrals_mcp.contexts.networks import ResearchNetwork
from referrals_mcp.contexts.subjects import Subject

# A handle older than this is refused, so a forgotten one cannot start a run days later.
_HANDLE_TTL = timedelta(hours=24)
_LABEL = b"referrals-mcp job handles"


def handle_key(secret: str) -> bytes:
    """The Fernet key derived from a server secret of at least 32 characters, under a label of
    its own, so the handles share no key with what else the secret signs.
    """
    return base64.urlsafe_b64encode(hmac.digest(secret.encode(), _LABEL, hashlib.sha256))


class Handles:
    def __init__(self, key: bytes) -> None:
        self._fernet: Fernet = Fernet(key)

    def seal(self, state: JobState) -> str:
        return self._fernet.encrypt(state.model_dump_json().encode()).decode()

    def open(self, job_id: str) -> JobState | None:
        """The state sealed in `job_id`, or None for an id this server did not seal, with
        another key, or more than a day ago.
        """
        try:
            sealed = self._fernet.decrypt(job_id, ttl=int(_HANDLE_TTL.total_seconds()))
            return JobState.model_validate_json(sealed)
        except InvalidToken, ValidationError:
            return None


class ResearchPerson(BaseModel):
    """A due-diligence report on a person."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["research_person"] = "research_person"
    subject: Subject


type JobRequest = Annotated[
    ResearchPerson | ResearchNetwork | GetNetwork | ResearchLead, Field(discriminator="kind")
]


class JobState(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    request: JobRequest
    chat_id: str
    # Seconds since the epoch: the next call may come to another process.
    started_at: float
    # The request was made again after the chat of an earlier run was gone.
    restarted: bool = False
