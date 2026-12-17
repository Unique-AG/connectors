import asyncio
from collections.abc import AsyncIterator
import io
import time

from cryptography.fernet import Fernet
import pytest

from referrals_mcp.contexts import Handles
from referrals_mcp.contexts import JobFailedError
from referrals_mcp.contexts import JobProgress
from referrals_mcp.contexts import Jobs
from referrals_mcp.contexts import JobStatus
from referrals_mcp.contexts import NetworkSettings
from referrals_mcp.contexts import ResearchNetwork
from referrals_mcp.contexts import Subject
from referrals_mcp.contexts import UnknownJobError
from referrals_mcp.contexts.jobs.handles import JobState
from referrals_mcp.contexts.space_chat import delete_chat
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamSettings
from tests.offline_server import fake_job_settings
from tests.offline_server import fake_network_settings
from tests.offline_server import FakeSpace
from tests.offline_server import HANDLE_KEY

ADA = ResearchNetwork(
    client=Subject(first_name="Ada", last_name="Example", location="Exampleville")
)


class Clock:
    """Seconds that only move when a test moves them."""

    def __init__(self) -> None:
        self.now: float = time.time()

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def upstream(
    upstream_settings: UpstreamSettings, space: FakeSpace
) -> AsyncIterator[Upstream]:
    async with open_upstream(upstream_settings, space.transport()) as opened:
        yield opened


def new_jobs(upstream: Upstream, clock: Clock, network: NetworkSettings | None = None) -> Jobs:
    """A server's jobs, as each process of the server builds them from the same key."""
    return Jobs(
        upstream=upstream,
        settings=fake_job_settings(),
        handles=Handles(HANDLE_KEY),
        network=network or fake_network_settings(),
        clock=clock,
    )


@pytest.fixture
def network_settings() -> NetworkSettings:
    return fake_network_settings()


@pytest.fixture
def jobs(upstream: Upstream, clock: Clock) -> Jobs:
    return new_jobs(upstream, clock)


async def test_another_process_finishes_a_job_from_its_id(
    jobs: Jobs,
    space: FakeSpace,
    *,
    upstream: Upstream,
    clock: Clock,
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False)
    space.hold = False

    done = await new_jobs(upstream, clock).get(running.job_id)

    assert done.status == "done"
    assert done.restarted is False
    assert done.network is not None
    assert len(space.bodies("/space/chat")) == 1


async def test_keeps_the_person_out_of_the_job_id(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True

    running = await jobs.start(ADA, to_end=False)

    assert "Ada" not in running.job_id
    assert "chat_1" not in running.job_id


@pytest.mark.parametrize(
    "job_id",
    [
        pytest.param(
            Fernet(Fernet.generate_key()).encrypt(b"{}").decode(), id="sealed with another key"
        ),
        pytest.param("not-a-job-id", id="not sealed"),
        pytest.param(Fernet(HANDLE_KEY).encrypt(b'{"chat_id": "chat_1"}').decode(), id="no state"),
    ],
)
async def test_refuses_a_job_id_it_did_not_seal(jobs: Jobs, space: FakeSpace, job_id: str) -> None:
    with pytest.raises(UnknownJobError):
        await jobs.get(job_id)

    assert space.requests == []


async def test_refuses_a_job_id_more_than_a_day_old(jobs: Jobs, space: FakeSpace) -> None:
    state = JobState(request=ADA, chat_id="chat_1", started_at=time.time() - 90_000)
    sealed = Fernet(HANDLE_KEY).encrypt_at_time(
        state.model_dump_json().encode(), int(time.time()) - 90_000
    )

    with pytest.raises(UnknownJobError):
        await jobs.get(sealed.decode())

    assert space.requests == []


async def test_makes_the_request_again_when_its_chat_was_cleared(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False)
    space.deleted.append("chat_1")
    space.hold = False

    done = await jobs.get(running.job_id)

    assert done.status == "done"
    assert done.restarted is True
    assert len(space.bodies("/space/chat")) == 2


async def test_gives_up_after_the_maximum_run_time(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False)
    clock.now += network_settings.max_run_seconds + 1

    with pytest.raises(JobFailedError, match=r"^The space did not finish in time\.$"):
        await jobs.get(running.job_id)

    assert space.deleted == ["chat_1"]


async def test_reports_the_running_time(jobs: Jobs, space: FakeSpace, clock: Clock) -> None:
    space.hold = True
    started = await jobs.start(ADA, to_end=False)
    clock.now += 4

    later = await jobs.get(started.job_id)

    assert started.running_seconds == 0
    assert later.status == "running"
    assert later.running_seconds == 4


@pytest.fixture
def long_jobs(upstream: Upstream, clock: Clock) -> Jobs:
    """Jobs whose space may take an hour, so a test's clock can pass minutes."""
    return new_jobs(
        upstream, clock, fake_network_settings().model_copy(update={"max_run_seconds": 3600})
    )


async def test_says_how_far_a_running_job_has_got(
    long_jobs: Jobs, space: FakeSpace, clock: Clock
) -> None:
    space.segments = [
        {"segmentKind": "PROCESS", "text": "Searched", "completedAt": "2026-12-11T10:00:00.000Z"},
        {"segmentKind": "PROCESS", "text": "Searching"},
    ]
    started = await long_jobs.start(ADA, to_end=False)
    clock.now += 125

    later = await long_jobs.get(started.job_id)

    assert started.progress == "Researching the network: 2 steps, 0 s so far."
    assert later.progress == "Researching the network: 2 steps, 2 min so far."


async def test_says_no_steps_before_the_space_has_taken_one(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True

    started = await jobs.start(ADA, to_end=False)

    assert started.progress == "Researching the network: no steps yet, 0 s so far."


async def test_gives_no_progress_once_the_job_is_done(jobs: Jobs) -> None:
    done = await jobs.start(ADA, to_end=False)

    assert done.status == "done"
    assert done.progress is None


async def test_passes_the_progress_on_after_each_poll_while_it_runs(
    long_jobs: Jobs, space: FakeSpace, clock: Clock
) -> None:
    space.hold = True
    passed: list[JobProgress] = []

    async def on_progress(progress: JobProgress) -> None:
        passed.append(progress)
        clock.now += 30
        if len(passed) == 3:
            space.hold = False

    done = await long_jobs.start(ADA, to_end=True, on_progress=on_progress)

    assert done.status == "done"
    assert [(p.stage, p.message) for p in passed] == [
        ("running", "Researching the network: no steps yet, 0 s so far."),
        ("running", "Researching the network: no steps yet, 30 s so far."),
        ("running", "Researching the network: no steps yet, 1 min so far."),
        ("done", "Done in 1 min."),
    ]
    assert all(p.request == ADA for p in passed)
    waited = [p.waited_seconds for p in passed]
    assert waited == sorted(set(waited))


async def test_says_when_it_asks_the_space_to_finish_its_answer(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.answers = [{"text": "No block yet.", "completedAt": "2026-12-15T10:00:00Z"}]
    passed: list[str] = []

    async def on_progress(progress: JobProgress) -> None:
        passed.append(progress.message)
        space.hold = True

    running = await jobs.start(
        ResearchNetwork(client="cw-ab12cd"), to_end=False, on_progress=on_progress
    )

    assert passed[0] == "Researching the network: no steps yet, 0 s so far."
    assert running.progress == "Asking the space to finish its answer: no steps yet, 0 s so far."


async def test_passes_on_why_a_job_failed(jobs: Jobs, space: FakeSpace) -> None:
    space.answer = {"text": "", "completedAt": "2026-12-11T10:00:00.000Z"}
    passed: list[JobProgress] = []

    async def on_progress(progress: JobProgress) -> None:
        passed.append(progress)

    with pytest.raises(JobFailedError):
        _ = await jobs.start(ADA, to_end=True, on_progress=on_progress)

    assert [(p.stage, p.message) for p in passed] == [
        ("failed", "The space finished without writing an answer.")
    ]


async def test_finishes_the_job_when_its_progress_cannot_be_passed_on(
    jobs: Jobs, space: FakeSpace, server_log: io.StringIO
) -> None:
    space.hold = True
    calls: list[None] = []

    async def on_progress(_progress: JobProgress) -> None:
        calls.append(None)
        space.hold = len(calls) < 2
        raise RuntimeError("The client is gone")

    done = await jobs.start(ADA, to_end=True, on_progress=on_progress)

    assert done.status == "done"
    assert space.deleted == ["chat_1"]
    assert "Could not report a job's progress" in server_log.getvalue()


async def test_deletes_the_chat_at_once_when_cancelled_while_waiting_to_retry(
    upstream: Upstream, space: FakeSpace
) -> None:
    space.delete_errors = [422]
    task = asyncio.create_task(delete_chat(upstream, chat_id="chat_1", retry_after_seconds=60))
    while not space.requests:
        await asyncio.sleep(0.001)
    await asyncio.sleep(0.01)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert space.deleted == ["chat_1"]


async def test_retries_the_delete_at_once_when_the_job_is_already_being_cancelled(
    upstream: Upstream, space: FakeSpace
) -> None:
    space.delete_errors = [422]

    async def cancelled_job() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            await delete_chat(upstream, chat_id="chat_1", retry_after_seconds=60)

    task = asyncio.create_task(cancelled_job())
    await asyncio.sleep(0.01)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=5)
    assert space.deleted == ["chat_1"]


async def test_gives_the_result_to_both_of_two_polls_as_the_job_finishes(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False)
    polls = [asyncio.create_task(jobs.get(running.job_id)) for _ in range(2)]
    await asyncio.sleep(0.05)
    space.hold = False

    first, second = await asyncio.gather(*polls)

    assert (first.status, first.restarted) == ("done", False)
    assert (second.status, second.restarted) == ("done", False)
    assert same_network(second, first)
    assert len(space.bodies("/space/chat")) == 1


async def test_takes_an_answer_that_came_in_after_the_maximum_run_time(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False)
    space.hold = False
    clock.now += network_settings.max_run_seconds + 1

    done = await jobs.get(running.job_id)

    assert done.status == "done"
    assert done.restarted is False


async def test_makes_the_request_again_for_a_finished_job_after_the_maximum_run_time(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    finished = await jobs.start(ADA, to_end=False)
    clock.now += network_settings.max_run_seconds + 1

    again = await jobs.get(finished.job_id)

    assert again.status == "done"
    assert again.restarted is True
    assert len(space.bodies("/space/chat")) == 2


async def test_keeps_saying_a_job_was_restarted_until_it_ends(jobs: Jobs, space: FakeSpace) -> None:
    finished = await jobs.start(ADA, to_end=False)
    space.hold = True
    restarted = await jobs.get(finished.job_id)
    space.hold = False

    done = await jobs.get(restarted.job_id)

    assert restarted.status == "running"
    assert restarted.restarted is True
    assert done.status == "done"
    assert done.restarted is True


async def test_makes_the_request_again_for_a_restarted_job_once_its_chat_is_gone_too(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False)
    space.hold = True
    restarted = await jobs.get(finished.job_id)
    space.deleted.append("chat_2")

    again = await jobs.get(restarted.job_id)

    assert again.restarted is True
    assert len(space.bodies("/space/chat")) == 3


async def test_fails_when_the_new_chat_is_gone_within_the_same_call(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False)
    space.deleted.append("chat_2")

    with pytest.raises(JobFailedError, match="^The job's chat was deleted while it ran.$"):
        await jobs.get(finished.job_id)

    assert len(space.bodies("/space/chat")) == 2


async def test_gives_a_failure_to_both_of_two_polls(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False)
    clock.now += network_settings.max_run_seconds + 1

    outcomes = await asyncio.gather(
        jobs.get(running.job_id),
        jobs.get(running.job_id),
        return_exceptions=True,
    )

    assert [str(outcome) for outcome in outcomes] == ["The space did not finish in time."] * 2
    assert len(space.bodies("/space/chat")) == 1


async def test_a_second_poll_follows_the_chat_a_first_poll_restarted_the_job_in(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False)
    space.hold = True
    first = asyncio.create_task(jobs.get(finished.job_id))
    while len(space.bodies("/space/message")) < 2:
        await asyncio.sleep(0.001)
    second = asyncio.create_task(jobs.get(finished.job_id))
    await asyncio.sleep(0.05)
    space.hold = False

    outcomes = await asyncio.gather(first, second)

    assert [outcome.restarted for outcome in outcomes] == [True, True]
    assert len(space.bodies("/space/chat")) == 2


async def test_cancelling_a_poll_deletes_the_chat_it_restarted_the_job_in(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False)
    space.hold = True
    task = asyncio.create_task(jobs.get(finished.job_id))
    while len(space.bodies("/space/message")) < 2:
        await asyncio.sleep(0.001)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert space.deleted == ["chat_1", "chat_2"]


async def test_cancelling_a_poll_leaves_the_job_running(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False)
    task = asyncio.create_task(jobs.get(running.job_id))
    await asyncio.sleep(0.01)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert space.deleted == []


async def test_fails_when_unique_answers_in_a_shape_it_cannot_read(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.garbled_polls = 1

    with pytest.raises(JobFailedError, match="^Unique could not run the request"):
        await jobs.start(ADA, to_end=False)

    assert space.deleted == ["chat_1"]


async def test_cancelling_a_restarted_job_deletes_its_new_chat(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    task = asyncio.create_task(jobs.start(ADA, to_end=True))
    while not space.bodies("/space/message"):
        await asyncio.sleep(0.001)
    space.deleted.append("chat_1")
    while len(space.bodies("/space/message")) < 2:
        await asyncio.sleep(0.001)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert space.deleted == ["chat_1", "chat_2"]


@pytest.fixture
def keeping_jobs(upstream: Upstream, clock: Clock) -> Jobs:
    return Jobs(
        upstream=upstream,
        settings=fake_job_settings().model_copy(update={"keep_chats": True}),
        handles=Handles(HANDLE_KEY),
        network=fake_network_settings(),
        clock=clock,
    )


async def test_keeps_the_chat_of_a_finished_job_with_keep_chats(
    keeping_jobs: Jobs, space: FakeSpace
) -> None:
    done = await keeping_jobs.start(ADA, to_end=False)

    assert done.status == "done"
    assert space.deleted == []
    assert [r for r in space.requests if r.method == "DELETE"] == []


async def test_reads_a_kept_chat_again_for_a_done_job_s_id(
    keeping_jobs: Jobs, space: FakeSpace
) -> None:
    done = await keeping_jobs.start(ADA, to_end=False)

    again = await keeping_jobs.get(done.job_id)

    assert again.status == "done"
    assert again.restarted is False
    assert same_network(again, done)
    assert len(space.bodies("/space/chat")) == 1


async def test_keeps_the_chat_of_a_failed_job_with_keep_chats(
    keeping_jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await keeping_jobs.start(ADA, to_end=False)
    clock.now += network_settings.max_run_seconds + 1

    with pytest.raises(JobFailedError, match=r"^The space did not finish in time\.$"):
        await keeping_jobs.get(running.job_id)

    assert space.deleted == []


async def test_keeps_the_chat_of_a_cancelled_job_with_keep_chats(
    keeping_jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    task = asyncio.create_task(keeping_jobs.start(ADA, to_end=True))
    while not space.bodies("/space/message"):
        await asyncio.sleep(0.001)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert space.deleted == []


def same_network(one: JobStatus, other: JobStatus) -> bool:
    """Whether two results hold the same network: each seals its own `network_id`."""
    assert one.network is not None
    assert other.network is not None
    return one.network.model_copy(update={"network_id": None}) == other.network.model_copy(
        update={"network_id": None}
    )
