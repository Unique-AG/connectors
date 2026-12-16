from collections import OrderedDict
from collections.abc import Callable
import hashlib
import time
from typing import Literal

from pydantic import BaseModel
from pydantic import Field
from pydantic import JsonValue
from pydantic import ValidationError

from referrals_mcp import contexts
from referrals_mcp.mcp.inputs.person import client_of
from referrals_mcp.mcp.inputs.person import OneLine
from referrals_mcp.mcp.inputs.person import Person

PROGRESS_APP_URI = "ui://referrals/progress.html"
type ResearchTool = Literal["research_network", "get_network", "research_lead", "research_person"]
# A day, the longest a job id lives, and room for far more jobs than run in one.
_KEEP_SECONDS = 86_400
_MAX_ENTRIES = 1000
STOPPED = "The research stopped."
STARTING = "Starting the research."


class ProgressBoard:
    """The latest progress of each job this process runs, for the progress view to read.

    The view has only the arguments of the tool call it belongs to, since a task's result comes
    at its end, so a job is found by what it is about: the kind of request and the person, or
    the client and lead. Keys are hashes, so the board holds no names. It is in memory, like the
    tasks, which the one replica the chart runs keeps. Two calls about the same person at once
    share one entry, so each view shows the latest of the two jobs.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock: Callable[[], float] = clock
        # Each job's last update, when it started, and where it stands.
        self._entries: OrderedDict[str, tuple[float, float, ProgressView]] = OrderedDict()

    def start(self, request: contexts.JobRequest) -> None:
        """Marks a job as starting, before it opens its chat: a view then never takes the end of
        an earlier job for the same request as this one's.
        """
        self._put(request, self._clock(), ProgressView(stage="running", message=STARTING))

    def record(self, request: contexts.JobRequest, view: ProgressView) -> None:
        """Keeps `view` as the job's latest. A failure is kept as `STOPPED`: its reason may quote
        the space, which may name a person. A view of a task shows the reason from its own
        result; a view of a call that returned a job id shows `STOPPED`, and the model, which
        gets the reason from get_job, tells the user.
        """
        if view.stage == "failed":
            view = ProgressView(stage="failed", message=STOPPED)
        entry = self._entries.get(_request_key(request))
        self._put(request, self._clock() if entry is None else entry[1], view)

    def _put(self, request: contexts.JobRequest, started_at: float, view: ProgressView) -> None:
        key = _request_key(request)
        self._entries[key] = (self._clock(), started_at, view)
        self._entries.move_to_end(key)
        while len(self._entries) > _MAX_ENTRIES:
            _ = self._entries.popitem(last=False)

    def read(self, tool: ResearchTool, arguments: dict[str, JsonValue]) -> ProgressView:
        """The latest progress of the job a call of `tool` with `arguments` started."""
        key = _arguments_key(tool, arguments)
        entry = None if key is None else self._entries.get(key)
        if entry is None or self._clock() - entry[0] > _KEEP_SECONDS:
            return ProgressView(stage="unknown", message="")
        return entry[2].model_copy(update={"running_seconds": self._clock() - entry[1]})


class ProgressView(BaseModel):
    """Where the job a research tool call started stands."""

    stage: Literal["unknown", "running", "done", "failed"] = Field(
        description="`unknown` until the job has started."
    )
    message: str = Field(
        description="Where it stands, e.g. `Researching the network: 4 steps, 2 min so far.`, "
        "or why it failed."
    )
    running_seconds: float | None = Field(
        default=None,
        description="How long ago the job started, so a view can tell this job from an earlier "
        "one for the same request; null until it has started.",
    )


class _LeadArguments(BaseModel):
    client_id: str
    lead: OneLine


class _NetworkArguments(BaseModel):
    person: Person


class _PersonArguments(BaseModel):
    first_name: OneLine
    last_name: OneLine
    location: OneLine


def _arguments_key(tool: ResearchTool, arguments: dict[str, JsonValue]) -> str | None:
    """The key of the job a call of `tool` with `arguments` starts, read as that tool reads
    them; None for arguments the tool would refuse.
    """
    try:
        if tool == "research_lead":
            lead = _LeadArguments.model_validate(arguments)
            return _key("lead", lead.client_id, lead.lead)
        if tool == "research_person":
            person = _PersonArguments.model_validate(arguments)
            return _key("person", person.first_name, person.last_name, person.location)
        return _client_key(client_of(_NetworkArguments.model_validate(arguments).person))
    except ValidationError:
        return None


def _request_key(request: contexts.JobRequest) -> str:
    if isinstance(request, contexts.ResearchPerson):
        subject = request.subject
        return _key("person", subject.first_name, subject.last_name, subject.location)
    if isinstance(request, contexts.ResearchLead):
        return _key("lead", request.client, request.lead)
    # research_network and get_network: one network, and a job may move from one to the other.
    return _client_key(request.client)


def _client_key(client: contexts.Subject | str) -> str:
    if isinstance(client, str):
        return _key("network", client)
    return _key("network", client.first_name, client.last_name, client.location)


def _key(*parts: str) -> str:
    text = "\x1f".join(" ".join(part.split()).casefold() for part in parts)
    return hashlib.sha256(text.encode()).hexdigest()
