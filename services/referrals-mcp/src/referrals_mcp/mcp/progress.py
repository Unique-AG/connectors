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
from referrals_mcp.mcp.inputs.person import LeadIdOrName
from referrals_mcp.mcp.inputs.person import Person

type ResearchTool = Literal["research_network", "research_lead"]
# Outlives the longest-lived job id (8 days at JOBS_KEEP_RESULTS_BUSINESS_DAYS=5, plus a day for
# a clock change), with room for far more jobs than run in that time, each under up to two ids.
_KEEP_SECONDS = 9 * 86_400
_MAX_ENTRIES = 2000
STOPPED = "The research stopped."
STARTING = "Starting the research."


class ProgressBoard:
    """The latest progress of each job, in memory, keyed by a hash of the caller's grant and
    each id the job goes by. Holds no names.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock: Callable[[], float] = clock
        # Each job's last update, when it started, and where it stands.
        self._entries: OrderedDict[str, tuple[float, float, ProgressView]] = OrderedDict()
        # The tool each job on the board was started with.
        self._tools: dict[str, ResearchTool] = {}

    def start(self, caller: str | None, jobs: Sequence[str], *, tool: ResearchTool) -> None:
        """Marks the job of `tool` going by the ids `jobs` as starting, before it opens its chat."""
        started_at = self._clock()
        for job in jobs:
            key = _key(caller, job)
            self._tools[key] = tool
            self._put(key, started_at, ProgressView(stage="running", message=STARTING))

    def record(self, caller: str | None, jobs: Sequence[str], view: ProgressView) -> None:
        """Keeps `view` as the latest of the job going by the ids `jobs`. A failure is kept as
        `STOPPED`, since its reason may quote the space.
        """
        if view.stage == "failed":
            view = ProgressView(stage="failed", message=STOPPED, steps=view.steps)
        for job in jobs:
            key = _key(caller, job)
            entry = self._entries.get(key)
            self._put(key, self._clock() if entry is None else entry[1], view)

    def _put(self, key: str, started_at: float, view: ProgressView) -> None:
        self._entries[key] = (self._clock(), started_at, view)
        self._entries.move_to_end(key)
        while len(self._entries) > _MAX_ENTRIES:
            dropped, _ = self._entries.popitem(last=False)
            _ = self._tools.pop(dropped, None)

    def tool_of(self, caller: str | None, job: str) -> ResearchTool | None:
        """The tool that started the caller's job going by the id `job`, if it is on the board."""
        return self._tools.get(_key(caller, job))

    def read(self, caller: str | None, job: str) -> ProgressView:
        """The latest progress of the caller's job going by the id `job`."""
        entry = self._entries.get(_key(caller, job))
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
        description="How long ago the job started; null until it has started.",
    )
    network_id: str | None = Field(
        default=None,
        description="Once the job is done, the id of the network it is about, for the map.",
    )
    credits: contexts.CreditsLeft | None = Field(
        default=None, description="Null on a server that does not charge credits."
    )


def takes_arguments(
    tool: ResearchTool,
    arguments: dict[str, JsonValue],
    jobs: contexts.Jobs,
    *,
    client: contexts.ClientScope,
) -> bool:
    """Whether `tool` takes `arguments`, read as that tool reads them."""
    try:
        if tool == "research_lead":
            lead = _LeadArguments.model_validate(arguments)
            # A lead's research may outlive its network's day, and reading progress reads no
            # network, so its id is taken at any age.
            _ = jobs.network(lead.network_id, client=client, any_age=True)
        else:
            _ = _NetworkArguments.model_validate(arguments)
    except ValidationError, contexts.UnknownJobError:
        return False
    return True


class _LeadArguments(BaseModel):
    network_id: NetworkId
    lead: LeadIdOrName


class _NetworkArguments(BaseModel):
    person: Person


def _key(caller: str | None, job: str) -> str:
    # Without sign-in, on loopback, every call is the one local caller.
    return hashlib.sha256("\x1f".join([caller or "", job]).encode()).hexdigest()
