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
from referrals_mcp.contexts import NetworkSource
from referrals_mcp.contexts import ResearchLead
from referrals_mcp.contexts import ResearchNetwork
from referrals_mcp.contexts import Subject
from referrals_mcp.contexts import UnknownJobError
from referrals_mcp.contexts.jobs.handles import JobState
from referrals_mcp.contexts.jobs.jobs import TooManyJobsError
from referrals_mcp.contexts.space_chat import delete_chat
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamSettings
from tests.network_data import answer
from tests.network_data import DONE_BLOCK
from tests.network_data import LEAD_BLOCK
from tests.offline_server import fake_job_settings
from tests.offline_server import fake_network_settings
from tests.offline_server import FakeSpace
from tests.offline_server import HANDLE_KEY

CALLER = "g-caller"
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
        handles=Handles(HANDLE_KEY, clock=clock),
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
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.hold = False

    done = await new_jobs(upstream, clock).get(running.job_id, caller=CALLER)

    assert done.status == "done"
    assert done.restarted is False
    assert done.network is not None
    assert len(space.bodies("/space/chat")) == 1


async def test_keeps_the_person_out_of_the_job_id(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True

    running = await jobs.start(ADA, to_end=False, caller=CALLER)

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
        await jobs.get(job_id, caller=CALLER)

    assert space.requests == []


async def test_refuses_a_job_id_more_than_a_day_old(jobs: Jobs, space: FakeSpace) -> None:
    state = JobState(
        request=ADA, chat_id="chat_1", started_at=time.time() - 90_000, issued_at=time.time()
    )
    sealed = Fernet(HANDLE_KEY).encrypt_at_time(
        state.model_dump_json().encode(), int(time.time()) - 90_000
    )

    with pytest.raises(UnknownJobError):
        await jobs.get(sealed.decode(), caller=CALLER)

    assert space.requests == []


async def test_makes_the_request_again_when_its_chat_was_cleared(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.deleted.append("chat_1")
    space.hold = False

    done = await jobs.get(running.job_id, caller=CALLER)

    assert done.status == "done"
    assert done.restarted is True
    assert len(space.bodies("/space/chat")) == 2


async def test_gives_up_after_the_maximum_run_time(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += network_settings.max_run_seconds + 1

    with pytest.raises(JobFailedError, match=r"^The space did not finish in time\.$"):
        await jobs.get(running.job_id, caller=CALLER)

    assert space.deleted == ["chat_1"]


async def test_reports_the_running_time(jobs: Jobs, space: FakeSpace, clock: Clock) -> None:
    space.hold = True
    started = await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += 4

    later = await jobs.get(started.job_id, caller=CALLER)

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
    started = await long_jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += 125

    later = await long_jobs.get(started.job_id, caller=CALLER)

    assert started.progress == "Researching the network: 2 steps, 0 s so far."
    assert later.progress == "Researching the network: 2 steps, 2 min so far."


async def test_says_no_steps_before_the_space_has_taken_one(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True

    started = await jobs.start(ADA, to_end=False, caller=CALLER)

    assert started.progress == "Researching the network: no steps yet, 0 s so far."


async def test_gives_no_progress_once_the_job_is_done(jobs: Jobs) -> None:
    done = await jobs.start(ADA, to_end=False, caller=CALLER)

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

    done = await long_jobs.start(ADA, to_end=True, on_progress=on_progress, caller=CALLER)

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
        ResearchNetwork(client="cw-ab12cd"), to_end=False, on_progress=on_progress, caller=CALLER
    )

    assert passed[0] == "Researching the network: no steps yet, 0 s so far."
    assert running.progress == "Asking the space to finish its answer: no steps yet, 0 s so far."


async def test_passes_on_why_a_job_failed(jobs: Jobs, space: FakeSpace) -> None:
    space.answer = {"text": "", "completedAt": "2026-12-11T10:00:00.000Z"}
    passed: list[JobProgress] = []

    async def on_progress(progress: JobProgress) -> None:
        passed.append(progress)

    with pytest.raises(JobFailedError):
        _ = await jobs.start(ADA, to_end=True, on_progress=on_progress, caller=CALLER)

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

    done = await jobs.start(ADA, to_end=True, on_progress=on_progress, caller=CALLER)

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
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    polls = [asyncio.create_task(jobs.get(running.job_id, caller=CALLER)) for _ in range(2)]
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
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.hold = False
    clock.now += network_settings.max_run_seconds + 1

    done = await jobs.get(running.job_id, caller=CALLER)

    assert done.status == "done"
    assert done.restarted is False


async def test_makes_the_request_again_for_a_finished_job_after_the_maximum_run_time(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    finished = await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += network_settings.max_run_seconds + 1

    again = await jobs.get(finished.job_id, caller=CALLER)

    assert again.status == "done"
    assert again.restarted is True
    assert len(space.bodies("/space/chat")) == 2


async def test_keeps_saying_a_job_was_restarted_until_it_ends(jobs: Jobs, space: FakeSpace) -> None:
    finished = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.hold = True
    restarted = await jobs.get(finished.job_id, caller=CALLER)
    space.hold = False

    done = await jobs.get(restarted.job_id, caller=CALLER)

    assert restarted.status == "running"
    assert restarted.restarted is True
    assert done.status == "done"
    assert done.restarted is True


async def test_makes_the_request_again_for_a_restarted_job_once_its_chat_is_gone_too(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.hold = True
    restarted = await jobs.get(finished.job_id, caller=CALLER)
    space.deleted.append("chat_2")

    again = await jobs.get(restarted.job_id, caller=CALLER)

    assert again.restarted is True
    assert len(space.bodies("/space/chat")) == 3


async def test_fails_when_the_new_chat_is_gone_within_the_same_call(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.deleted.append("chat_2")

    with pytest.raises(JobFailedError, match="^The job's chat was deleted while it ran.$"):
        await jobs.get(finished.job_id, caller=CALLER)

    assert len(space.bodies("/space/chat")) == 2


async def test_gives_a_failure_to_both_of_two_polls(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += network_settings.max_run_seconds + 1

    outcomes = await asyncio.gather(
        jobs.get(running.job_id, caller=CALLER),
        jobs.get(running.job_id, caller=CALLER),
        return_exceptions=True,
    )

    assert [str(outcome) for outcome in outcomes] == ["The space did not finish in time."] * 2
    assert len(space.bodies("/space/chat")) == 1


async def test_a_second_poll_follows_the_chat_a_first_poll_restarted_the_job_in(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.hold = True
    first = asyncio.create_task(jobs.get(finished.job_id, caller=CALLER))
    while len(space.bodies("/space/message")) < 2:
        await asyncio.sleep(0.001)
    second = asyncio.create_task(jobs.get(finished.job_id, caller=CALLER))
    await asyncio.sleep(0.05)
    space.hold = False

    outcomes = await asyncio.gather(first, second)

    assert [outcome.restarted for outcome in outcomes] == [True, True]
    assert len(space.bodies("/space/chat")) == 2


async def test_cancelling_a_poll_deletes_the_chat_it_restarted_the_job_in(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.hold = True
    task = asyncio.create_task(jobs.get(finished.job_id, caller=CALLER))
    while len(space.bodies("/space/message")) < 2:
        await asyncio.sleep(0.001)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert space.deleted == ["chat_1", "chat_2"]


async def test_cancelling_a_poll_leaves_the_job_running(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    task = asyncio.create_task(jobs.get(running.job_id, caller=CALLER))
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
        await jobs.start(ADA, to_end=False, caller=CALLER)

    assert space.deleted == ["chat_1"]


async def test_cancelling_a_restarted_job_deletes_its_new_chat(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    task = asyncio.create_task(jobs.start(ADA, to_end=True, caller=CALLER))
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
    done = await keeping_jobs.start(ADA, to_end=False, caller=CALLER)

    assert done.status == "done"
    assert space.deleted == []
    assert [r for r in space.requests if r.method == "DELETE"] == []


async def test_reads_a_kept_chat_again_for_a_done_job_s_id(
    keeping_jobs: Jobs, space: FakeSpace
) -> None:
    done = await keeping_jobs.start(ADA, to_end=False, caller=CALLER)

    again = await keeping_jobs.get(done.job_id, caller=CALLER)

    assert again.status == "done"
    assert again.restarted is False
    assert same_network(again, done)
    assert len(space.bodies("/space/chat")) == 1


async def test_keeps_the_chat_of_a_failed_job_with_keep_chats(
    keeping_jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await keeping_jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += network_settings.max_run_seconds + 1

    with pytest.raises(JobFailedError, match=r"^The space did not finish in time\.$"):
        await keeping_jobs.get(running.job_id, caller=CALLER)

    assert space.deleted == []


async def test_keeps_the_chat_of_a_cancelled_job_with_keep_chats(
    keeping_jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    task = asyncio.create_task(keeping_jobs.start(ADA, to_end=True, caller=CALLER))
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


async def test_lists_a_kept_chat_in_the_run_user_s_chats(
    keeping_jobs: Jobs, space: FakeSpace
) -> None:
    _ = await keeping_jobs.start(ADA, to_end=False, caller=CALLER)

    [chat] = space.bodies("/space/chat")
    assert chat["visible"] is True


async def test_refuses_a_job_id_whose_request_was_made_more_than_a_day_ago(
    jobs: Jobs, space: FakeSpace
) -> None:
    """However often it was sealed again since, as every get_job does."""
    state = JobState(
        request=ADA, chat_id="chat_1", started_at=time.time(), issued_at=time.time() - 90_000
    )

    with pytest.raises(UnknownJobError):
        await jobs.get(Handles(HANDLE_KEY).seal(state), caller=CALLER)

    assert space.requests == []


async def test_gives_no_network_id_once_a_lead_s_network_has_expired(
    jobs: Jobs, *, clock: Clock, space: FakeSpace
) -> None:
    network = NetworkSource(
        content_id="cont_1", client_id="cw-ab12cd", issued_at=clock.now - 86_398
    )
    space.answer = answer(LEAD_BLOCK)
    space.hold = True
    running = await jobs.start(
        ResearchLead(network=network, lead="cn-0123456789ab"), to_end=False, caller=CALLER
    )
    clock.now += 4
    space.hold = False

    done = await jobs.get(running.job_id, caller=CALLER)

    assert done.network is not None
    assert done.network.network_id is None
    assert "no map to show" in done.next_step


async def test_ends_a_job_id_and_its_network_a_day_after_the_first_request_despite_a_restart(
    jobs: Jobs, clock: Clock
) -> None:
    done = await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += 86_000
    again = await jobs.get(done.job_id, caller=CALLER)
    assert again.network is not None
    assert again.network.network_id is not None
    clock.now += 401

    with pytest.raises(UnknownJobError):
        await jobs.get(again.job_id, caller=CALLER)
    with pytest.raises(UnknownJobError):
        _ = jobs.network(again.network.network_id)
    assert again.restarted is True


async def test_follows_a_lead_s_research_past_the_day_of_its_network(
    jobs: Jobs, *, clock: Clock, space: FakeSpace
) -> None:
    network = NetworkSource(
        content_id="cont_1", client_id="cw-ab12cd", issued_at=clock.now - 86_398
    )
    space.hold = True
    running = await jobs.start(
        ResearchLead(network=network, lead="cn-0123456789ab"), to_end=False, caller=CALLER
    )
    clock.now += 4

    still = await jobs.get(running.job_id, caller=CALLER)

    assert still.status == "running"


def capped_jobs(upstream: Upstream, clock: Clock) -> Jobs:
    """A server's jobs that run one at a time."""
    return Jobs(
        upstream=upstream,
        settings=fake_job_settings().model_copy(update={"max_running": 1}),
        handles=Handles(HANDLE_KEY),
        network=fake_network_settings(),
        clock=clock,
    )


async def test_refuses_a_new_job_while_the_most_it_runs_are_running(
    upstream: Upstream, clock: Clock, space: FakeSpace
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    running = await jobs.start(ADA, to_end=False, caller=CALLER)

    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, caller=CALLER)

    assert running.status == "running"
    assert len(space.bodies("/space/chat")) == 1


async def test_frees_a_job_s_place_once_it_ends(
    upstream: Upstream, clock: Clock, space: FakeSpace
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.hold = False
    done = await jobs.get(running.job_id, caller=CALLER)

    after = await jobs.start(ADA, to_end=False, caller=CALLER)

    assert done.status == "done"
    assert after.status == "done"


async def test_holds_the_place_of_a_job_nobody_polls_until_its_run_time_is_up(
    upstream: Upstream, clock: Clock, *, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, caller=CALLER)

    clock.now += network_settings.max_run_seconds - 1
    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += 2
    later = await jobs.start(ADA, to_end=False, caller=CALLER)

    assert later.status == "running"
    # The overdue run was stopped before the new one opened.
    assert [(r.method, r.url.path) for r in space.requests if r.method != "GET"] == [
        ("POST", "/space/chat"),
        ("POST", "/space/message"),
        ("DELETE", "/space/chat/chat_1"),
        ("POST", "/space/chat"),
        ("POST", "/space/message"),
    ]


async def test_keeps_the_place_of_an_overdue_run_its_chat_could_not_be_deleted_for(
    upstream: Upstream, clock: Clock, *, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += network_settings.max_run_seconds + 1
    space.delete_errors = [500, 500]

    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, caller=CALLER)
    later = await jobs.start(ADA, to_end=False, caller=CALLER)

    assert later.status == "running"
    assert space.deleted == ["chat_1"]


async def test_frees_the_place_of_an_overdue_run_that_ended_and_keeps_its_answer(
    upstream: Upstream, clock: Clock, *, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    finished = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.hold = False
    clock.now += network_settings.max_run_seconds + 1

    later = await jobs.start(ADA, to_end=False, caller=CALLER)
    collected = await jobs.get(finished.job_id, caller=CALLER)

    assert later.status == "done"
    assert collected.status == "done"
    assert collected.restarted is False
    assert space.deleted == ["chat_2", "chat_1"]


async def test_fails_a_job_whose_overdue_run_was_stopped_rather_than_run_it_again(
    upstream: Upstream, clock: Clock, *, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    overdue = await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += network_settings.max_run_seconds + 1
    _ = await jobs.start(ADA, to_end=False, caller=CALLER)

    with pytest.raises(JobFailedError, match=r"^The space did not finish in time\.$"):
        await jobs.get(overdue.job_id, caller=CALLER)

    assert len(space.bodies("/space/chat")) == 2


async def test_keeps_an_overdue_run_whose_chat_cannot_be_read_until_it_can_be(
    upstream: Upstream, clock: Clock, *, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += network_settings.max_run_seconds + 1
    space.garbled_polls = 1

    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, caller=CALLER)
    later = await jobs.start(ADA, to_end=False, caller=CALLER)

    assert later.status == "running"
    assert space.deleted == ["chat_1"]


async def test_keeps_a_run_counted_whose_question_failed_and_chat_was_not_deleted(
    upstream: Upstream, clock: Clock, space: FakeSpace
) -> None:
    jobs = hourly_jobs(upstream, clock, max_running=1)
    space.message_errors = [422]
    space.delete_errors = [500, 500]
    with pytest.raises(JobFailedError):
        await jobs.start(ADA, to_end=False, caller=CALLER)

    with pytest.raises(TooManyJobsError, match="at once"):
        await jobs.start(ADA, to_end=False, caller=CALLER)

    assert space.deleted == []


async def test_stops_an_overdue_run_whose_answer_still_needs_a_follow_up(
    upstream: Upstream, clock: Clock, *, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.answer = {"text": "Still drawing the radar.", "completedAt": "2026-12-15T10:00:00Z"}
    space.hold = False
    clock.now += network_settings.max_run_seconds + 1

    with pytest.raises(JobFailedError, match="in the shape"):
        await jobs.start(ADA, to_end=True, caller=CALLER)

    assert space.deleted[0] == "chat_1"


async def test_gives_up_on_stopping_an_overdue_run_after_one_more_run_time(
    upstream: Upstream, clock: Clock, *, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += network_settings.max_run_seconds + 1
    space.delete_errors = [500, 500]
    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, caller=CALLER)
    clock.now += network_settings.max_run_seconds

    later = await jobs.start(ADA, to_end=False, caller=CALLER)

    assert later.status == "running"
    assert space.deleted == []


async def test_frees_the_place_of_a_run_that_ended_without_a_result_though_its_chat_stayed(
    upstream: Upstream, clock: Clock, space: FakeSpace
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.answer = {"text": "No block here.", "completedAt": "2026-12-15T10:00:00Z"}
    space.delete_errors = [500, 500]
    with pytest.raises(JobFailedError, match="in the shape the request asks for"):
        await jobs.start(ADA, to_end=True, caller=CALLER)
    space.answer = answer(DONE_BLOCK)

    later = await jobs.start(ADA, to_end=False, caller=CALLER)

    assert later.status == "done"


async def test_keeps_the_place_of_a_cancelled_run_its_chat_could_not_be_deleted_for(
    upstream: Upstream, clock: Clock, space: FakeSpace
) -> None:
    jobs = capped_jobs(upstream, clock)
    space.hold = True
    space.delete_errors = [500, 500]
    task = asyncio.create_task(jobs.start(ADA, to_end=True, caller=CALLER))
    while not space.bodies("/space/message"):
        await asyncio.sleep(0.001)
    _ = task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, caller=CALLER)

    assert space.deleted == []


async def test_reports_no_failure_for_a_restart_the_limits_refused(
    upstream: Upstream, clock: Clock, space: FakeSpace
) -> None:
    jobs = hourly_jobs(upstream, clock)
    space.hold = True
    first = await jobs.start(ADA, to_end=False, caller=CALLER)
    _ = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.deleted.append("chat_1")
    reported: list[JobProgress] = []

    async def record(progress: JobProgress) -> None:
        reported.append(progress)

    with pytest.raises(TooManyJobsError):
        await jobs.get(first.job_id, caller=CALLER, on_progress=record)
    clock.now += 3601
    again = await jobs.get(first.job_id, caller=CALLER)

    assert reported == []
    assert again.restarted is True


async def test_runs_no_job_again_whose_new_id_would_expire_before_its_run_could_end(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    space.deleted.append("chat_1")
    clock.now += 86_400 - network_settings.max_run_seconds + 1

    with pytest.raises(UnknownJobError, match="made too long ago to run it again"):
        await jobs.get(running.job_id, caller=CALLER)

    assert len(space.bodies("/space/chat")) == 1


async def test_counts_a_job_another_process_started_once_it_is_polled(
    upstream: Upstream, clock: Clock, space: FakeSpace
) -> None:
    space.hold = True
    running = await capped_jobs(upstream, clock).start(ADA, to_end=False, caller=CALLER)
    restarted = capped_jobs(upstream, clock)

    _ = await restarted.get(running.job_id, caller=CALLER)

    with pytest.raises(TooManyJobsError):
        await restarted.start(ADA, to_end=False, caller=CALLER)


def hourly_jobs(upstream: Upstream, clock: Clock, *, max_running: int = 10) -> Jobs:
    """A server's jobs that let each caller start two an hour."""
    return Jobs(
        upstream=upstream,
        settings=fake_job_settings().model_copy(
            update={"starts_per_hour": 2, "max_running": max_running}
        ),
        handles=Handles(HANDLE_KEY),
        network=fake_network_settings(),
        clock=clock,
    )


async def test_refuses_a_caller_s_start_past_its_hourly_limit_but_not_another_s(
    upstream: Upstream, clock: Clock
) -> None:
    jobs = hourly_jobs(upstream, clock)
    for _ in range(2):
        _ = await jobs.start(ADA, to_end=False, caller=CALLER)

    with pytest.raises(TooManyJobsError, match="started 2 researches in the last hour"):
        await jobs.start(ADA, to_end=False, caller=CALLER)
    other = await jobs.start(ADA, to_end=False, caller="g-other")
    clock.now += 3601
    later = await jobs.start(ADA, to_end=False, caller=CALLER)

    assert other.status == "done"
    assert later.status == "done"


async def test_counts_a_job_made_again_against_the_caller_s_hourly_limit(
    upstream: Upstream, clock: Clock, space: FakeSpace
) -> None:
    jobs = hourly_jobs(upstream, clock)
    done = await jobs.start(ADA, to_end=False, caller=CALLER)
    _ = await jobs.get(done.job_id, caller=CALLER)

    with pytest.raises(JobFailedError, match="started 2 researches in the last hour"):
        await jobs.get(done.job_id, caller=CALLER)

    assert len(space.bodies("/space/chat")) == 2


async def test_counts_no_start_that_was_refused_or_opened_no_chat(
    upstream: Upstream, clock: Clock, space: FakeSpace
) -> None:
    jobs = hourly_jobs(upstream, clock, max_running=1)
    space.hold = True
    running = await jobs.start(ADA, to_end=False, caller=CALLER)
    for _ in range(3):
        with pytest.raises(TooManyJobsError, match="at once"):
            await jobs.start(ADA, to_end=False, caller=CALLER)
    space.hold = False
    _ = await jobs.get(running.job_id, caller=CALLER)
    space.message_errors = [422]
    with pytest.raises(JobFailedError):
        await jobs.start(ADA, to_end=False, caller=CALLER)

    second = await jobs.start(ADA, to_end=False, caller=CALLER)

    assert second.status == "done"
