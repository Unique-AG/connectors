from collections import OrderedDict
from collections.abc import Callable, Sequence
import hashlib
import time
from typing import Literal

from pydantic import BaseModel
from pydantic import Field
from pydantic import JsonValue
from pydantic import ValidationError

from referrals_mcp import contexts
from referrals_mcp.mcp.inputs.network import NetworkId
from referrals_mcp.mcp.inputs.person import client_of
from referrals_mcp.mcp.inputs.person import OneLine
from referrals_mcp.mcp.inputs.person import Person

type ResearchTool = Literal["research_network", "research_lead"]
# The longest a job id lives: from a Friday to the end of JOBS_KEEP_RESULTS_BUSINESS_DAYS at its
# most, 5, business days after it, 8 days, and a day more for a night the clocks go back. And room
# for far more jobs than run in that time, each under up to three keys.
_KEEP_SECONDS = 9 * 86_400
_MAX_ENTRIES = 3000
STOPPED = "The research stopped."
STARTING = "Starting the research."


class ProgressBoard:
    """The latest progress of each job, in memory, keyed by a hash of the caller's grant with each
    id the job goes by, its run id and its task id, so two jobs of one sign-in for one person
    never share an entry. It also keeps the latest under what the job is about, for a view that
    names no job. A sign-in never reads another's job, and the board holds no names.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock: Callable[[], float] = clock
        # Each job's last update, when it started, and where it stands.
        self._entries: OrderedDict[str, tuple[float, float, ProgressView]] = OrderedDict()

    def start(
        self, caller: str | None, request: contexts.JobRequest, *, jobs: Sequence[str]
    ) -> None:
        """Marks a job going by the ids `jobs` as starting, before it opens its chat: a view then
        never takes the end of an earlier job for the same request as this one's.
        """
        started_at = self._clock()
        for key in _keys(caller, request, jobs):
            self._put(key, started_at, ProgressView(stage="running", message=STARTING))

    def record(
        self,
        caller: str | None,
        request: contexts.JobRequest,
        view: ProgressView,
        *,
        jobs: Sequence[str],
    ) -> None:
        """Keeps `view` as the job's latest. A failure is kept as `STOPPED`: its reason may quote
        the space, which may name a person. The model gets the reason from the research's own
        result and tells the user.
        """
        if view.stage == "failed":
            view = ProgressView(stage="failed", message=STOPPED, steps=view.steps)
        for key in _keys(caller, request, jobs):
            entry = self._entries.get(key)
            self._put(key, self._clock() if entry is None else entry[1], view)

    def _put(self, key: str, started_at: float, view: ProgressView) -> None:
        self._entries[key] = (self._clock(), started_at, view)
        self._entries.move_to_end(key)
        while len(self._entries) > _MAX_ENTRIES:
            _ = self._entries.popitem(last=False)

    def read(
        self, caller: str | None, request: contexts.JobRequest | None, *, job: str | None
    ) -> ProgressView:
        """The latest progress of the caller's job `job`, or without one, of its latest job for
        `request`.
        """
        if job is not None:
            entry = self._entries.get(_job_key(caller, job))
        else:
            entry = None if request is None else self._entries.get(_request_key(caller, request))
        if entry is None or self._clock() - entry[0] > _KEEP_SECONDS:
            return ProgressView(stage="unknown", message="")
        return entry[2].model_copy(update={"running_seconds": self._clock() - entry[1]})


class ProgressView(BaseModel):
    """Where the job a research tool call started stands."""

    stage: Literal["unknown", "running", "done", "failed"] = Field(
        description="`unknown` until the job has started."
    )
    message: str = Field(
        description="Where it stands, e.g. `Researching the network: 4 steps, 2 min so far.`."
    )
    steps: int = Field(default=0, description="The steps the research has taken so far.")
    running_seconds: float | None = Field(
        default=None,
        description="How long ago the job started, so a view can tell this job from an earlier "
        "one for the same request; null until it has started.",
    )
    network_id: str | None = Field(
        default=None,
        description="Once the job is done, the id of the network it is about, for the map.",
    )


def request_of(
    tool: ResearchTool,
    arguments: dict[str, JsonValue],
    jobs: contexts.Jobs,
    *,
    client: contexts.ClientScope,
) -> contexts.JobRequest | None:
    """The request a call of `tool` with `arguments` makes, read as that tool reads them; None
    for arguments the tool would refuse.
    """
    try:
        if tool == "research_lead":
            lead = _LeadArguments.model_validate(arguments)
            # A lead's research may outlive its network's day, and reading progress reads no
            # network, so its id is taken at any age.
            network = jobs.network(lead.network_id, client=client, any_age=True)
            return contexts.ResearchLead(network=network, lead=lead.lead)
        person = _NetworkArguments.model_validate(arguments).person
        return contexts.ResearchNetwork(client=client_of(person))
    except ValidationError, contexts.UnknownJobError:
        return None


class _LeadArguments(BaseModel):
    network_id: NetworkId
    lead: OneLine


class _NetworkArguments(BaseModel):
    person: Person


def _keys(caller: str | None, request: contexts.JobRequest, jobs: Sequence[str]) -> list[str]:
    return [_request_key(caller, request), *(_job_key(caller, job) for job in jobs)]


def _job_key(caller: str | None, job: str) -> str:
    # An id is kept as it is: it is not a name a person typed.
    text = "\x1f".join([caller or "", "job", job])
    return hashlib.sha256(text.encode()).hexdigest()


def _request_key(caller: str | None, request: contexts.JobRequest) -> str:
    # Without sign-in, on loopback, every call is the one local caller.
    scope = caller or ""
    if isinstance(request, contexts.ResearchLead):
        return _key(scope, "lead", request.client, request.lead)
    # research_network, and the network a finished one is read again as: one network.
    client = request.client
    if isinstance(client, str):
        return _key(scope, "network", client)
    return _key(scope, "network", client.first_name, client.last_name, client.location)


def _key(scope: str, *parts: str) -> str:
    """The scope as it is, then the parts however they are spaced or cased."""
    text = "\x1f".join([scope, *(" ".join(part.split()).casefold() for part in parts)])
    return hashlib.sha256(text.encode()).hexdigest()
