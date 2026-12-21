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
from referrals_mcp.mcp.inputs.person import OneLine
from referrals_mcp.mcp.inputs.person import Person

type ResearchTool = Literal["research_network", "research_lead"]
# The longest a job id lives: from a Friday to the end of JOBS_KEEP_RESULTS_BUSINESS_DAYS at its
# most, 5, business days after it, 8 days, and a day more for a night the clocks go back. And room
# for far more jobs than run in that time, each under up to two ids.
_KEEP_SECONDS = 9 * 86_400
_MAX_ENTRIES = 2000
STOPPED = "The research stopped."
STARTING = "Starting the research."


class ProgressBoard:
    """The latest progress of each job, in memory, keyed by a hash of the caller's grant and an
    id the job goes by: its progress id, which every job_id it is given opens to, and the id of
    the task it runs as. Two jobs never share an entry, a sign-in never reads another's job, and
    the board holds no names.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock: Callable[[], float] = clock
        # Each job's last update, when it started, and where it stands.
        self._entries: OrderedDict[str, tuple[float, float, ProgressView]] = OrderedDict()

    def start(self, caller: str | None, jobs: Sequence[str]) -> None:
        """Marks the job going by the ids `jobs` as starting, before it opens its chat."""
        started_at = self._clock()
        for job in jobs:
            self._put(
                _key(caller, job), started_at, ProgressView(stage="running", message=STARTING)
            )

    def record(self, caller: str | None, jobs: Sequence[str], view: ProgressView) -> None:
        """Keeps `view` as the latest of the job going by the ids `jobs`. A failure is kept as
        `STOPPED`: its reason may quote the space, which may name a person. The model gets the
        reason from the research's own result and tells the user.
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
            _ = self._entries.popitem(last=False)

    def read(self, caller: str | None, job: str | None) -> ProgressView:
        """The latest progress of the caller's job going by the id `job`; `unknown` for None, a
        job id sealed before jobs had a progress id.
        """
        entry = None if job is None else self._entries.get(_key(caller, job))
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
    lead: OneLine


class _NetworkArguments(BaseModel):
    person: Person


def _key(caller: str | None, job: str) -> str:
    # Without sign-in, on loopback, every call is the one local caller.
    return hashlib.sha256("\x1f".join([caller or "", job]).encode()).hexdigest()
