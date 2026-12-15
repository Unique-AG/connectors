import asyncio
from collections.abc import Callable
import contextvars
import logging
import time
from typing import Literal
import uuid

from opentelemetry import trace
from opentelemetry.trace import Link
from opentelemetry.trace import SpanContext
from opentelemetry.trace import Status
from opentelemetry.trace import StatusCode
from pydantic import BaseModel
from pydantic import Field

from referrals_mcp.contexts.jobs.settings import JobSettings
from referrals_mcp.contexts.networks import ask_network
from referrals_mcp.contexts.networks import NetworkRequest
from referrals_mcp.contexts.networks import NetworkResult
from referrals_mcp.contexts.networks import NetworkSettings
from referrals_mcp.contexts.reports import Report
from referrals_mcp.contexts.reports import ReportSettings
from referrals_mcp.contexts.reports import research_person
from referrals_mcp.contexts.space_chat import SpaceAnswerError
from referrals_mcp.contexts.subjects import Subject
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
_TRACER = trace.get_tracer(__name__)

type JobRequest = Subject | NetworkRequest
type JobKind = Literal["research_person", "research_network", "get_network", "research_lead"]
type _Outcome = Report | NetworkResult | _Failure


class Jobs:
    """Runs requests to the spaces in the background and keeps their results in memory only.

    A request takes minutes or hours, longer than a client waits for one tool call. A call
    starts a job, or asks after one by its id, and waits up to `wait_seconds` for it. The jobs
    are kept in the order they started, at most `max_entries` of them. Making room evicts a job
    the client has read first, then the oldest unread one, and never a running one.
    """

    def __init__(
        self,
        *,
        upstream: Upstream,
        settings: JobSettings,
        reports: ReportSettings,
        network: NetworkSettings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._upstream: Upstream = upstream
        self._settings: JobSettings = settings
        self._reports: ReportSettings = reports
        self._network: NetworkSettings = network
        self._clock: Callable[[], float] = clock
        self._jobs: dict[str, _Job] = {}

    async def start(self, request: JobRequest, *, to_end: bool) -> JobStatus:
        """Starts a job for `request` and waits for it a while, or with `to_end` until it ends.

        `to_end` is for a caller that is itself a background task, which the client tracks and
        can cancel: cancelling it cancels the job, and nobody polls the job afterwards.
        """
        job = self._start(request)
        if not to_end:
            return await self._wait(job)
        job.read = True
        _ = await job.task
        return self._done(job)

    async def get(self, job_id: str) -> JobStatus:
        """Waits a while for the job, and returns where it stands."""
        job = self._jobs.get(job_id)
        if job is None:
            raise UnknownJobError(
                "No job has this id any more: it was cleared, or the server restarted. Make "
                "the request again."
            )
        return await self._wait(job)

    async def close(self) -> None:
        """Cancels every running job, each of which deletes its chat as it stops."""
        running = [job.task for job in self._jobs.values() if not job.task.done()]
        for task in running:
            _ = task.cancel()
        _ = await asyncio.gather(*running, return_exceptions=True)
        self._jobs.clear()

    async def _wait(self, job: _Job) -> JobStatus:
        _ = await asyncio.wait({job.task}, timeout=self._settings.wait_seconds)
        if not job.task.done():
            return JobStatus(
                status="running",
                job_id=job.id,
                kind=job.kind,
                running_seconds=self._running_seconds(job),
                report=None,
                network=None,
                next_step=(
                    f"The job is still running. Call get_job now with job_id {job.id}, and keep "
                    "calling it until status is done. Do not stop, and do not ask the user "
                    "whether to go on: they asked for the result, not for progress."
                ),
            )
        job.read = True
        return self._done(job)

    def _done(self, job: _Job) -> JobStatus:
        outcome = job.task.result()
        if isinstance(outcome, _Failure):
            raise JobFailedError(outcome.reason)
        report = outcome if isinstance(outcome, Report) else None
        network = outcome if isinstance(outcome, NetworkResult) else None
        return JobStatus(
            status="done",
            job_id=job.id,
            kind=job.kind,
            running_seconds=self._running_seconds(job),
            report=report,
            network=network,
            next_step=_next_step(job.kind, network),
        )

    def _running_seconds(self, job: _Job) -> int:
        ended_at = self._clock() if job.finished_at is None else job.finished_at
        return int(ended_at - job.started_at)

    def _start(self, request: JobRequest) -> _Job:
        if len(self._jobs) >= self._settings.max_entries:
            self._evict_one()
        job_id = str(uuid.uuid4())
        kind: JobKind = "research_person" if isinstance(request, Subject) else request.kind
        caller = trace.get_current_span().get_span_context()
        # In the tool call's context, so this line joins the call's id to the job's: the job's
        # own lines carry the job id and their own trace, if tracing is on.
        _LOGGER.info("Job started", extra={"job_id": job_id, "job_kind": kind})
        job = _Job(
            job_id=job_id,
            kind=kind,
            started_at=self._clock(),
            # An empty context: the job outlives the call, so it gets a trace of its own, linked
            # to the call.
            task=asyncio.create_task(
                self._run(job_id, request, caller=caller, kind=kind),
                name=f"job-{job_id}",
                context=contextvars.Context(),
            ),
        )
        job.task.add_done_callback(lambda _task: job.finish(self._clock()))
        self._jobs[job_id] = job
        return job

    def _evict_one(self) -> None:
        finished = [job for job in self._jobs.values() if job.finished_at is not None]
        victim = next((job for job in finished if job.read), None) or next(iter(finished), None)
        if victim is None or victim.finished_at is None:
            raise JobsBusyError("Too many jobs are running. Try again in a few minutes.")
        unread_seconds = self._clock() - victim.finished_at
        if not victim.read and unread_seconds < self._settings.unread_warn_seconds:
            _LOGGER.warning(
                "Evicted a job nobody read yet: the store is too small for the load",
                extra={"job_id": victim.id, "unread_seconds": int(unread_seconds)},
            )
        del self._jobs[victim.id]

    async def _run(
        self, job_id: str, request: JobRequest, *, caller: SpanContext, kind: JobKind
    ) -> _Outcome:
        with _TRACER.start_as_current_span(
            "job",
            links=[Link(caller)] if caller.is_valid else [],
            attributes={"job.id": job_id, "job.kind": kind},
        ) as span:
            try:
                outcome = await self._outcome(job_id, request)
            except asyncio.CancelledError:
                _LOGGER.warning("A job was cancelled", extra={"job_id": job_id})
                span.set_status(Status(StatusCode.ERROR))
                span.set_attribute("job.cancelled", True)
                raise
            if isinstance(outcome, _Failure):
                span.set_status(Status(StatusCode.ERROR))
            return outcome

    async def _outcome(self, job_id: str, request: JobRequest) -> _Outcome:
        try:
            return await self._work(job_id, request)
        except SpaceAnswerError as error:
            # Its message may quote the space's answer, so it is not logged.
            _LOGGER.warning("The space gave no usable answer", extra={"job_id": job_id})
            return _Failure(reason=str(error))
        except UpstreamError:
            # Its message names Unique's URL and quotes the error body: neither reaches the caller.
            _LOGGER.warning(
                "Unique failed a job's request", extra={"job_id": job_id}, exc_info=True
            )
            return _Failure(reason="Unique could not run the request. Try again later.")
        except Exception:
            _LOGGER.exception("A job failed unexpectedly", extra={"job_id": job_id})
            return _Failure(reason="The request failed unexpectedly.")

    async def _work(self, job_id: str, request: JobRequest) -> Report | NetworkResult:
        if isinstance(request, Subject):
            return await research_person(
                upstream=self._upstream,
                settings=self._reports,
                subject=request,
                poll_interval_seconds=self._settings.poll_interval_seconds,
                job_id=job_id,
            )
        return await ask_network(
            upstream=self._upstream,
            settings=self._network,
            request=request,
            poll_interval_seconds=self._settings.poll_interval_seconds,
            job_id=job_id,
        )


def _next_step(kind: JobKind, network: NetworkResult | None) -> str:
    if network is None:
        return "Show the user the report text, keeping its numbered citations and sources."
    if network.status == "needs_choice":
        return (
            "The name fits more than one person. Show the user the candidates, ask which one "
            "they mean, then make the same request with client_id set to that candidate's id."
        )
    if network.status == "not_found":
        return (
            "Nobody matching the name and place was found. Tell the user, and ask for a fuller "
            "name or a more precise place."
        )
    if kind == "research_lead":
        return "Show the user what the research found on the lead, with its sources."
    shown = (
        "Show the user the narrative, then the leads by rank with the reason for each. Keep the "
        "client_id: get_network reads this result again and research_lead takes it."
    )
    if network.status == "partial":
        return f"{shown} Say that the research stopped before it covered everyone."
    return shown


class _Job:
    __slots__: tuple[str, ...] = ("finished_at", "id", "kind", "read", "started_at", "task")

    def __init__(
        self,
        *,
        job_id: str,
        kind: JobKind,
        started_at: float,
        task: asyncio.Task[_Outcome],
    ) -> None:
        self.id: str = job_id
        self.kind: JobKind = kind
        self.started_at: float = started_at
        self.task: asyncio.Task[_Outcome] = task
        self.read: bool = False
        self.finished_at: float | None = None

    def finish(self, at: float) -> None:
        self.finished_at = at


class _Failure(BaseModel):
    reason: str


class JobStatus(BaseModel):
    """Where a job stands. While it is running, call get_job with its job_id."""

    status: Literal["running", "done"] = Field(
        description="`running`: call get_job with job_id. `done`: see report or network."
    )
    job_id: str = Field(description="Pass it to get_job while the job is running.")
    kind: JobKind = Field(description="The request the job runs.")
    running_seconds: int = Field(description="Seconds the job has run, or took once it is done.")
    report: Report | None = Field(
        description="For research_person, once status is done; otherwise null."
    )
    network: NetworkResult | None = Field(
        description="For the network requests, once status is done; otherwise null."
    )
    next_step: str = Field(description="What to do with this result.")


class JobFailedError(Exception):
    """The job ran but gave no result. Its message says why, for the caller."""


class UnknownJobError(Exception):
    """No job has the id asked about."""


class JobsBusyError(Exception):
    """The store is full of running jobs."""
