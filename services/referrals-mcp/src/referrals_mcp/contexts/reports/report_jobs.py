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

from referrals_mcp.contexts.reports.prompt import Subject
from referrals_mcp.contexts.reports.run_report import Report
from referrals_mcp.contexts.reports.run_report import ReportFailedError
from referrals_mcp.contexts.reports.run_report import run_report
from referrals_mcp.contexts.reports.settings import ReportSettings
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
_TRACER = trace.get_tracer(__name__)


class ReportJobs:
    """Runs reports in the background and keeps their results in memory only.

    A report takes minutes, longer than a client waits for one tool call. A call starts a job, or
    asks after one by its id, and waits up to `wait_seconds` for it. The jobs are kept in the
    order they started, at most `max_entries` of them. Making room evicts a report the client
    has read first, then the oldest unread one, and never a running one. A job id this store no
    longer knows, because it was evicted or the server restarted, starts the report again under
    that same id, so a client that repeats it finds the new run rather than starting another.
    """

    def __init__(
        self,
        *,
        upstream: Upstream,
        settings: ReportSettings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._upstream: Upstream = upstream
        self._settings: ReportSettings = settings
        self._clock: Callable[[], float] = clock
        self._jobs: dict[str, _Job] = {}

    async def request(self, *, subject: Subject, job_id: str | None) -> ReportStatus:
        job = self._jobs.get(job_id) if job_id is not None else None
        if job is not None and job.subject != subject:
            raise JobMismatchError(
                "This job id belongs to a report on someone else. Leave job_id out to start one."
            )
        restarted = job is None and job_id is not None
        if job is None:
            job = self._start(subject, job_id or str(uuid.uuid4()))
        _ = await asyncio.wait({job.task}, timeout=self._settings.wait_seconds)
        ended_at = self._clock() if job.finished_at is None else job.finished_at
        running_seconds = int(ended_at - job.started_at)
        if not job.task.done():
            return ReportStatus(
                status="running",
                job_id=job.id,
                restarted=restarted,
                running_seconds=running_seconds,
                report=None,
                next_step=(
                    f"The report is still being written. Call this tool again now with job_id "
                    f"{job.id} and the same first_name, last_name and location, and keep calling "
                    "until status is done. Do not stop, and do not ask the user whether to go "
                    "on: they asked for the report, not for progress."
                ),
            )
        job.read = True
        return self._done(job, restarted=restarted, running_seconds=running_seconds)

    async def run_to_end(self, *, subject: Subject) -> ReportStatus:
        """Runs a report and waits for it however long it takes.

        For a caller that is itself a background task, which the client tracks and can cancel:
        cancelling it cancels the report, and nobody polls the job by its id afterwards.
        """
        job = self._start(subject, str(uuid.uuid4()))
        job.read = True
        _ = await job.task
        return self._done(job, restarted=False, running_seconds=int(self._clock() - job.started_at))

    def _done(self, job: _Job, *, restarted: bool, running_seconds: int) -> ReportStatus:
        outcome = job.task.result()
        if isinstance(outcome, _Failure):
            raise ReportFailedError(outcome.reason)
        return ReportStatus(
            status="done",
            job_id=job.id,
            restarted=restarted,
            running_seconds=running_seconds,
            report=outcome,
            next_step="Show the user the report text, keeping its numbered citations and sources.",
        )

    async def close(self) -> None:
        """Cancels every running report, each of which deletes its chat as it stops."""
        running = [job.task for job in self._jobs.values() if not job.task.done()]
        for task in running:
            _ = task.cancel()
        _ = await asyncio.gather(*running, return_exceptions=True)
        self._jobs.clear()

    def _start(self, subject: Subject, job_id: str) -> _Job:
        if len(self._jobs) >= self._settings.max_entries:
            self._evict_one()
        caller = trace.get_current_span().get_span_context()
        # In the tool call's context, so this line joins the call's id to the job's: the report's
        # own lines carry the job id and their own trace, if tracing is on.
        _LOGGER.info("Report started", extra={"job_id": job_id})
        job = _Job(
            job_id=job_id,
            subject=subject,
            started_at=self._clock(),
            # An empty context: the report outlives the call, so it gets a trace of its own,
            # linked to the call.
            task=asyncio.create_task(
                self._run(job_id, subject, caller),
                name=f"report-{job_id}",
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
            raise ReportsBusyError("Too many reports are running. Try again in a few minutes.")
        unread_seconds = self._clock() - victim.finished_at
        if not victim.read and unread_seconds < self._settings.unread_warn_seconds:
            _LOGGER.warning(
                "Evicted a report nobody read yet: the store is too small for the load",
                extra={"job_id": victim.id, "unread_seconds": int(unread_seconds)},
            )
        del self._jobs[victim.id]

    async def _run(self, job_id: str, subject: Subject, caller: SpanContext) -> Report | _Failure:
        with _TRACER.start_as_current_span(
            "report",
            links=[Link(caller)] if caller.is_valid else [],
            attributes={"report.job_id": job_id},
        ) as span:
            try:
                outcome = await self._outcome(job_id, subject)
            except asyncio.CancelledError:
                _LOGGER.warning("A report was cancelled", extra={"job_id": job_id})
                span.set_status(Status(StatusCode.ERROR))
                span.set_attribute("report.cancelled", True)
                raise
            if isinstance(outcome, _Failure):
                span.set_status(Status(StatusCode.ERROR))
            return outcome

    async def _outcome(self, job_id: str, subject: Subject) -> Report | _Failure:
        try:
            return await run_report(
                job_id=job_id,
                upstream=self._upstream,
                space_id=self._settings.space_id,
                prompt=self._settings.prompt,
                subject=subject,
                poll_interval_seconds=self._settings.poll_interval_seconds,
                max_run_seconds=self._settings.max_run_seconds,
            )
        except ReportFailedError as error:
            _LOGGER.warning(
                "The space gave no usable report", extra={"job_id": job_id}, exc_info=True
            )
            return _Failure(reason=str(error))
        except UpstreamError:
            # Its message names Unique's URL and quotes the error body: neither reaches the caller.
            _LOGGER.warning(
                "Unique failed a report's request", extra={"job_id": job_id}, exc_info=True
            )
            return _Failure(reason="Unique could not run the report. Try again later.")
        except Exception:
            _LOGGER.exception("A report failed unexpectedly", extra={"job_id": job_id})
            return _Failure(reason="The report failed unexpectedly.")


class _Job:
    __slots__: tuple[str, ...] = ("finished_at", "id", "read", "started_at", "subject", "task")

    def __init__(
        self,
        *,
        job_id: str,
        subject: Subject,
        started_at: float,
        task: asyncio.Task[Report | _Failure],
    ) -> None:
        self.id: str = job_id
        self.subject: Subject = subject
        self.started_at: float = started_at
        self.task: asyncio.Task[Report | _Failure] = task
        self.read: bool = False
        self.finished_at: float | None = None

    def finish(self, at: float) -> None:
        self.finished_at = at


class _Failure(BaseModel):
    reason: str


class ReportStatus(BaseModel):
    """Where a report stands. Call again with `job_id` while it is running."""

    status: Literal["running", "done"] = Field(
        description="`running`: call again with job_id and the same person. `done`: see report."
    )
    job_id: str = Field(description="Pass it back, with the same person, to get the report.")
    restarted: bool = Field(
        description=(
            "True when the job id given was no longer known, for example after a restart, so "
            "the report was started again under the same job id."
        )
    )
    running_seconds: int = Field(description="Seconds the report has run, or took once it is done.")
    report: Report | None = Field(description="The report once status is done, otherwise null.")
    next_step: str = Field(description="What to do with this result.")


class JobMismatchError(Exception):
    """A job id was given with another person than the one its report is on."""


class ReportsBusyError(Exception):
    """The store is full of running reports."""
