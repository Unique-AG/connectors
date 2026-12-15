import asyncio
from collections.abc import AsyncIterator
import logging

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
import pytest

from referrals_mcp.contexts import JobFailedError
from referrals_mcp.contexts import Jobs
from referrals_mcp.contexts import JobsBusyError
from referrals_mcp.contexts import ReportSettings
from referrals_mcp.contexts import Subject
from referrals_mcp.contexts.space_chat import _delete_chat
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import UpstreamSettings
from tests.offline_server import fake_job_settings
from tests.offline_server import fake_network_settings
from tests.offline_server import FakeSpace

ADA = Subject(first_name="Ada", last_name="Example", location="Exampleville")
BEA = Subject(first_name="Bea", last_name="Example", location="Exampleville")
CAL = Subject(first_name="Cal", last_name="Example", location="Exampleville")


class Clock:
    """Seconds that only move when a test moves them."""

    def __init__(self) -> None:
        self.now: float = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def jobs(
    upstream_settings: UpstreamSettings,
    report_settings: ReportSettings,
    *,
    space: FakeSpace,
    clock: Clock,
) -> AsyncIterator[Jobs]:
    """A store with room for two jobs."""
    async with open_upstream(upstream_settings, space.transport()) as upstream:
        store = Jobs(
            upstream=upstream,
            settings=fake_job_settings().model_copy(update={"max_entries": 2}),
            reports=report_settings,
            network=fake_network_settings(),
            clock=clock,
        )
        yield store
        await store.close()


async def start_unread(jobs: Jobs, space: FakeSpace, subject: Subject) -> str:
    """Starts a job that finishes without anyone reading it, and returns its job id."""
    space.hold = True
    status = await jobs.start(subject, to_end=False)
    space.hold = False
    await jobs._jobs[status.job_id].task
    return status.job_id


async def test_evicts_a_read_job_before_an_older_unread_one(jobs: Jobs, space: FakeSpace) -> None:
    unread = await start_unread(jobs, space, ADA)
    read = await jobs.start(BEA, to_end=False)

    await jobs.start(CAL, to_end=False)

    assert read.status == "done"
    assert unread in jobs._jobs
    assert read.job_id not in jobs._jobs


async def test_evicts_the_oldest_read_job_first(jobs: Jobs) -> None:
    first = await jobs.start(ADA, to_end=False)
    second = await jobs.start(BEA, to_end=False)

    await jobs.start(CAL, to_end=False)

    assert first.job_id not in jobs._jobs
    assert second.job_id in jobs._jobs


async def test_evicts_the_oldest_unread_job_when_none_was_read(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    first = await start_unread(jobs, space, ADA)
    second = await start_unread(jobs, space, BEA)
    clock.now += 301

    with caplog.at_level(logging.WARNING):
        await jobs.start(CAL, to_end=False)

    assert first not in jobs._jobs
    assert second in jobs._jobs
    assert "Evicted a job nobody read yet" not in caplog.text


async def test_warns_when_it_evicts_an_unread_job_younger_than_the_warning_age(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    first = await start_unread(jobs, space, ADA)
    await start_unread(jobs, space, BEA)
    clock.now += 299

    with caplog.at_level(logging.WARNING):
        await jobs.start(CAL, to_end=False)

    [record] = [r for r in caplog.records if r.getMessage().startswith("Evicted a job")]
    assert record.__dict__["job_id"] == first
    assert record.__dict__["unread_seconds"] == 299


async def test_never_evicts_a_running_job(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True
    first = await jobs.start(ADA, to_end=False)
    await jobs.start(BEA, to_end=False)

    with pytest.raises(JobsBusyError):
        await jobs.start(CAL, to_end=False)

    space.hold = False
    assert (await jobs.get(first.job_id)).status == "done"


async def test_cancels_running_jobs_and_deletes_their_chats_on_close(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    await jobs.start(ADA, to_end=False)

    await jobs.close()

    assert space.deleted == ["chat_1"]


async def test_marks_the_trace_of_a_cancelled_job(
    jobs: Jobs, space: FakeSpace, exporter: InMemorySpanExporter
) -> None:
    space.hold = True
    await jobs.start(ADA, to_end=False)

    await jobs.close()

    [job] = [span for span in exporter.get_finished_spans() if span.name == "job"]
    assert job.status.status_code is StatusCode.ERROR
    assert job.attributes is not None
    assert job.attributes["job.cancelled"] is True


async def test_gives_up_on_a_report_after_the_maximum_run_time(
    upstream_settings: UpstreamSettings, report_settings: ReportSettings, space: FakeSpace
) -> None:
    space.hold = True
    async with open_upstream(upstream_settings, space.transport()) as upstream:
        store = Jobs(
            upstream=upstream,
            settings=fake_job_settings().model_copy(update={"wait_seconds": 1}),
            reports=report_settings.model_copy(update={"max_run_seconds": 0.05}),
            network=fake_network_settings(),
        )
        with pytest.raises(JobFailedError, match="^The space did not finish in time.$"):
            await store.start(ADA, to_end=False)
        await store.close()

    assert space.deleted == ["chat_1"]


async def test_reports_the_running_time(jobs: Jobs, space: FakeSpace, clock: Clock) -> None:
    space.hold = True
    started = await jobs.start(ADA, to_end=False)
    clock.now += 42

    later = await jobs.get(started.job_id)

    assert later.status == "running"
    assert later.running_seconds == 42


async def test_stops_counting_the_running_time_once_the_job_ends(
    jobs: Jobs, space: FakeSpace, clock: Clock
) -> None:
    job_id = await start_unread(jobs, space, ADA)
    clock.now += 600

    done = await jobs.get(job_id)

    assert done.status == "done"
    assert done.running_seconds == 0


async def test_deletes_the_chat_at_once_when_cancelled_while_waiting_to_retry(
    upstream_settings: UpstreamSettings,
) -> None:
    space = FakeSpace()
    space.delete_errors = [422]
    async with open_upstream(upstream_settings, space.transport()) as upstream:
        task = asyncio.create_task(
            _delete_chat(log_fields={}, upstream=upstream, chat_id="chat_1", retry_after_seconds=60)
        )
        while not space.requests:
            await asyncio.sleep(0.001)
        await asyncio.sleep(0.01)
        _ = task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

    assert space.deleted == ["chat_1"]


async def test_retries_the_delete_at_once_when_the_report_is_already_being_cancelled(
    upstream_settings: UpstreamSettings,
) -> None:
    space = FakeSpace()
    space.delete_errors = [422]

    async def cancelled_report() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            async with open_upstream(upstream_settings, space.transport()) as upstream:
                await _delete_chat(
                    log_fields={}, upstream=upstream, chat_id="chat_1", retry_after_seconds=60
                )

    task = asyncio.create_task(cancelled_report())
    await asyncio.sleep(0.01)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=5)
    assert space.deleted == ["chat_1"]
