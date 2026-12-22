import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from datetime import UTC
import io
from typing import ClassVar
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from pydantic import BaseModel
from pydantic import ConfigDict
import pytest

from referrals_mcp.contexts import ClientScope
from referrals_mcp.contexts import Handles
from referrals_mcp.contexts import JobFailedError
from referrals_mcp.contexts import JobProgress
from referrals_mcp.contexts import Jobs
from referrals_mcp.contexts import JobSettings
from referrals_mcp.contexts import JobStatus
from referrals_mcp.contexts import NetworkSettings
from referrals_mcp.contexts import NetworkSource
from referrals_mcp.contexts import ResearchLead
from referrals_mcp.contexts import ResearchNetwork
from referrals_mcp.contexts import Subject
from referrals_mcp.contexts import UnknownJobError
from referrals_mcp.contexts.jobs.handles import JobState
from referrals_mcp.contexts.networks.requests import build_request
from referrals_mcp.contexts.networks.requests import NETWORK_PROMPT
from referrals_mcp.contexts.space_chat import delete_chat
from referrals_mcp.persistence import JobStore
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import Upstreams
from referrals_mcp.upstream import UpstreamSettings
from tests.network_data import answer
from tests.network_data import DONE_BLOCK
from tests.network_data import fake_handles
from tests.network_data import LEAD_BLOCK
from tests.offline_server import fake_job_settings
from tests.offline_server import fake_network_settings
from tests.offline_server import fake_persistence
from tests.offline_server import FakeSpace
from tests.offline_server import HANDLE_KEY

CLIENT = ClientScope(key="client-key-a", max_running_jobs=None)
ADA = ResearchNetwork(
    client=Subject(first_name="Ada", last_name="Example", location="Exampleville")
)


ZURICH = ZoneInfo("Europe/Zurich")
# A Tuesday morning, so a job started now is kept until Thursday ends.
TUESDAY_MORNING = datetime(2026, 12, 15, 10, tzinfo=ZURICH).timestamp()
HOUR = 3600
DAY = 24 * HOUR


class Clock:
    """Seconds that only move when a test moves them, from `TUESDAY_MORNING`."""

    def __init__(self) -> None:
        self.now: float = TUESDAY_MORNING

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


class Pool(BaseModel):
    """The pool users' clients and the jobs' records, which every process of a server shares."""

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True)

    upstreams: Upstreams
    store: JobStore


@pytest.fixture
async def pool(upstream_settings: UpstreamSettings, space: FakeSpace) -> AsyncIterator[Pool]:
    async with open_upstream(upstream_settings, space.transport()) as opened:
        yield Pool(upstreams=opened, store=fake_persistence().job_store)


def new_jobs(
    pool: Pool,
    clock: Clock,
    network: NetworkSettings | None = None,
    *,
    settings: JobSettings | None = None,
) -> Jobs:
    """A server's jobs, as each process of the server builds them from the same key."""
    return Jobs(
        upstreams=pool.upstreams,
        client_caps={},
        store=pool.store,
        settings=settings or fake_job_settings(),
        handles=fake_handles(HANDLE_KEY, clock),
        network=network or fake_network_settings(),
        clock=clock,
    )


@pytest.fixture
def network_settings() -> NetworkSettings:
    return fake_network_settings()


@pytest.fixture
def jobs(pool: Pool, clock: Clock) -> Jobs:
    return new_jobs(pool, clock)


async def test_another_process_finishes_a_job_from_its_id(
    jobs: Jobs,
    space: FakeSpace,
    *,
    pool: Pool,
    clock: Clock,
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False

    done = await new_jobs(pool, clock).get(running.job_id, client=CLIENT)

    assert done.status == "done"
    assert done.restarted is False
    assert done.network is not None
    assert len(space.bodies("/space/chat")) == 1


async def test_keeps_the_person_out_of_the_job_id(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True

    running = await jobs.start(ADA, to_end=False, client=CLIENT)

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
        await jobs.get(job_id, client=CLIENT)

    assert space.requests == []


async def test_makes_the_request_again_when_its_chat_was_cleared(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.deleted.append("chat_1")
    space.hold = False

    done = await jobs.get(running.job_id, client=CLIENT)

    assert done.status == "done"
    assert done.restarted is True
    assert len(space.bodies("/space/chat")) == 2


async def test_gives_up_after_the_maximum_run_time(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds + 1

    with pytest.raises(JobFailedError, match=r"^The space did not finish in time\.$"):
        await jobs.get(running.job_id, client=CLIENT)

    assert space.deleted == ["chat_1"]


async def test_reports_how_long_a_finished_job_took_however_late_it_is_read(
    jobs: Jobs, space: FakeSpace, clock: Clock
) -> None:
    finished = datetime.fromtimestamp(clock.now + 65, UTC).isoformat()
    space.answer = answer(DONE_BLOCK) | {"completedAt": finished}
    done = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += DAY

    again = await jobs.get(done.job_id, client=CLIENT)

    assert (done.running_seconds, again.running_seconds) == (65, 65)


async def test_finishes_a_job_whose_answer_has_a_completion_time_it_cannot_read(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.answer = answer(DONE_BLOCK) | {"completedAt": "yesterday"}

    done = await jobs.start(ADA, to_end=False, client=CLIENT)

    assert (done.status, done.running_seconds) == ("done", 0)
    assert space.deleted == []


async def test_reports_the_running_time(jobs: Jobs, space: FakeSpace, clock: Clock) -> None:
    space.hold = True
    started = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += 4

    later = await jobs.get(started.job_id, client=CLIENT)

    assert started.running_seconds == 0
    assert later.status == "running"
    assert later.running_seconds == 4


@pytest.fixture
def long_jobs(pool: Pool, clock: Clock) -> Jobs:
    """Jobs whose space may take an hour, so a test's clock can pass minutes."""
    return new_jobs(
        pool, clock, fake_network_settings().model_copy(update={"max_run_seconds": 3600})
    )


async def test_says_how_far_a_running_job_has_got(
    long_jobs: Jobs, space: FakeSpace, clock: Clock
) -> None:
    space.segments = [
        {"segmentKind": "PROCESS", "text": "Searched", "completedAt": "2026-12-11T10:00:00.000Z"},
        {"segmentKind": "PROCESS", "text": "Searching"},
    ]
    started = await long_jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += 125

    later = await long_jobs.get(started.job_id, client=CLIENT)

    assert started.progress == "Researching the network: 2 steps, 0 s so far."
    assert later.progress == "Researching the network: 2 steps, 2 min so far."


async def test_says_no_steps_before_the_space_has_taken_one(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True

    started = await jobs.start(ADA, to_end=False, client=CLIENT)

    assert started.progress == "Researching the network: no steps yet, 0 s so far."


async def test_gives_no_progress_once_the_job_is_done(jobs: Jobs) -> None:
    done = await jobs.start(ADA, to_end=False, client=CLIENT)

    assert done.status == "done"
    assert done.progress is None


async def test_passes_the_progress_on_after_each_poll_while_it_runs(
    long_jobs: Jobs, space: FakeSpace, clock: Clock
) -> None:
    finished = datetime.fromtimestamp(clock.now + 60, UTC).isoformat()
    space.answer = answer(DONE_BLOCK) | {"completedAt": finished}
    space.hold = True
    passed: list[JobProgress] = []

    async def on_progress(progress: JobProgress) -> None:
        passed.append(progress)
        clock.now += 30
        if len(passed) == 3:
            space.hold = False

    done = await long_jobs.start(ADA, to_end=True, on_progress=on_progress, client=CLIENT)

    assert done.status == "done"
    assert [(p.stage, p.message) for p in passed] == [
        ("running", "Researching the network: no steps yet, 0 s so far."),
        ("running", "Researching the network: no steps yet, 30 s so far."),
        ("running", "Researching the network: no steps yet, 1 min so far."),
        ("done", "Done in 1 min."),
    ]
    assert len({p.progress_id for p in passed}) == 1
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
        ResearchNetwork(client="cw-ab12cd"), to_end=False, on_progress=on_progress, client=CLIENT
    )

    assert passed[0] == "Researching the network: no steps yet, 0 s so far."
    assert running.progress == "Asking the space to finish its answer: no steps yet, 0 s so far."


async def test_passes_on_why_a_job_failed(jobs: Jobs, space: FakeSpace) -> None:
    space.answer = {"text": "", "completedAt": "2026-12-11T10:00:00.000Z"}
    passed: list[JobProgress] = []

    async def on_progress(progress: JobProgress) -> None:
        passed.append(progress)

    with pytest.raises(JobFailedError):
        _ = await jobs.start(ADA, to_end=True, on_progress=on_progress, client=CLIENT)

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

    done = await jobs.start(ADA, to_end=True, on_progress=on_progress, client=CLIENT)

    assert done.status == "done"
    assert "Could not report a job's progress" in server_log.getvalue()


async def test_deletes_the_chat_at_once_when_cancelled_while_waiting_to_retry(
    pool: Pool, space: FakeSpace
) -> None:
    space.delete_errors = [422]
    task = asyncio.create_task(
        delete_chat(pool.upstreams.of("user_fake"), chat_id="chat_1", retry_after_seconds=60)
    )
    while not space.requests:
        await asyncio.sleep(0.001)
    await asyncio.sleep(0.01)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert space.deleted == ["chat_1"]


async def test_retries_the_delete_at_once_when_the_job_is_already_being_cancelled(
    pool: Pool, space: FakeSpace
) -> None:
    space.delete_errors = [422]

    async def cancelled_job() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            await delete_chat(
                pool.upstreams.of("user_fake"), chat_id="chat_1", retry_after_seconds=60
            )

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
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    polls = [asyncio.create_task(jobs.get(running.job_id, client=CLIENT)) for _ in range(2)]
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
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False
    clock.now += network_settings.max_run_seconds + 1

    done = await jobs.get(running.job_id, client=CLIENT)

    assert done.status == "done"
    assert done.restarted is False


async def test_gives_a_finished_job_s_answer_again_after_the_maximum_run_time(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds + 1

    again = await jobs.get(finished.job_id, client=CLIENT)

    assert again.status == "done"
    assert again.restarted is False
    assert same_network(again, finished)
    assert len(space.bodies("/space/chat")) == 1


async def test_keeps_a_finished_job_s_chat_for_every_later_call_of_any_process(
    jobs: Jobs, space: FakeSpace, *, pool: Pool, clock: Clock
) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)

    first = await new_jobs(pool, clock).get(finished.job_id, client=CLIENT)
    second = await new_jobs(pool, clock).get(finished.job_id, client=CLIENT)

    assert [first.restarted, second.restarted] == [False, False]
    assert same_network(first, finished)
    assert same_network(second, finished)
    assert len(space.bodies("/space/chat")) == 1
    assert space.deleted == []


async def test_keeps_saying_a_job_was_restarted_until_it_ends(jobs: Jobs, space: FakeSpace) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.deleted.append("chat_1")
    space.hold = True
    restarted = await jobs.get(finished.job_id, client=CLIENT)
    space.hold = False

    done = await jobs.get(restarted.job_id, client=CLIENT)

    assert restarted.status == "running"
    assert restarted.restarted is True
    assert done.status == "done"
    assert done.restarted is True


async def test_keeps_a_job_s_progress_id_through_a_restart(jobs: Jobs, space: FakeSpace) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.deleted.append("chat_1")
    space.hold = True

    restarted = await jobs.get(finished.job_id, client=CLIENT)

    assert restarted.restarted is True
    assert jobs.progress_id_of(restarted.job_id, client=CLIENT) == jobs.progress_id_of(
        finished.job_id, client=CLIENT
    )


async def test_makes_the_request_again_for_a_restarted_job_once_its_chat_is_gone_too(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.deleted.append("chat_1")
    space.hold = True
    restarted = await jobs.get(finished.job_id, client=CLIENT)
    space.deleted.append("chat_2")

    again = await jobs.get(restarted.job_id, client=CLIENT)

    assert again.restarted is True
    assert len(space.bodies("/space/chat")) == 3


async def test_fails_when_the_new_chat_is_gone_within_the_same_call(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.deleted.extend(["chat_1", "chat_2"])

    with pytest.raises(JobFailedError, match="^The job's chat was deleted while it ran.$"):
        await jobs.get(finished.job_id, client=CLIENT)

    assert len(space.bodies("/space/chat")) == 2


async def test_gives_a_failure_to_both_of_two_polls(
    jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds + 1

    outcomes = await asyncio.gather(
        jobs.get(running.job_id, client=CLIENT),
        jobs.get(running.job_id, client=CLIENT),
        return_exceptions=True,
    )

    assert [str(outcome) for outcome in outcomes] == ["The space did not finish in time."] * 2
    assert len(space.bodies("/space/chat")) == 1


async def test_a_second_poll_follows_the_chat_a_first_poll_restarted_the_job_in(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.deleted.append("chat_1")
    space.hold = True
    first = asyncio.create_task(jobs.get(finished.job_id, client=CLIENT))
    while len(space.bodies("/space/message")) < 2:
        await asyncio.sleep(0.001)
    second = asyncio.create_task(jobs.get(finished.job_id, client=CLIENT))
    await asyncio.sleep(0.05)
    space.hold = False

    outcomes = await asyncio.gather(first, second)

    assert [outcome.restarted for outcome in outcomes] == [True, True]
    assert len(space.bodies("/space/chat")) == 2


async def test_cancelling_a_poll_deletes_the_chat_it_restarted_the_job_in(
    jobs: Jobs, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.deleted.append("chat_1")
    space.hold = True
    task = asyncio.create_task(jobs.get(finished.job_id, client=CLIENT))
    while len(space.bodies("/space/message")) < 2:
        await asyncio.sleep(0.001)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert space.deleted == ["chat_1", "chat_2"]


async def test_cancelling_a_poll_leaves_the_job_running(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    task = asyncio.create_task(jobs.get(running.job_id, client=CLIENT))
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
        await jobs.start(ADA, to_end=False, client=CLIENT)

    assert space.deleted == ["chat_1"]


async def test_cancelling_a_restarted_job_deletes_its_new_chat(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    task = asyncio.create_task(jobs.start(ADA, to_end=True, client=CLIENT))
    while not space.bodies("/space/message"):
        await asyncio.sleep(0.001)
    space.deleted.append("chat_1")
    while len(space.bodies("/space/message")) < 2:
        await asyncio.sleep(0.001)
    _ = task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    # The cleared chat may be deleted again, which unique-api answers as already gone.
    assert set(space.deleted) == {"chat_1", "chat_2"}


@pytest.fixture
def keeping_jobs(pool: Pool, clock: Clock) -> Jobs:
    return new_jobs(
        pool, clock, settings=fake_job_settings().model_copy(update={"keep_chats": True})
    )


async def test_forgets_an_expired_job_but_keeps_its_chat_with_keep_chats(
    keeping_jobs: Jobs, space: FakeSpace, *, pool: Pool, clock: Clock
) -> None:
    _ = await keeping_jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now = fake_handles(HANDLE_KEY).expires_at(clock.now) + 1

    await keeping_jobs.sweep()

    assert await pool.store.leases_started_before(clock.now) == []
    assert [r for r in space.requests if r.method == "DELETE"] == []


async def test_keeps_the_chat_of_a_finished_job_with_keep_chats(
    keeping_jobs: Jobs, space: FakeSpace
) -> None:
    done = await keeping_jobs.start(ADA, to_end=False, client=CLIENT)

    assert done.status == "done"
    assert space.deleted == []
    assert [r for r in space.requests if r.method == "DELETE"] == []


async def test_reads_a_kept_chat_again_for_a_done_job_s_id(
    keeping_jobs: Jobs, space: FakeSpace
) -> None:
    done = await keeping_jobs.start(ADA, to_end=False, client=CLIENT)

    again = await keeping_jobs.get(done.job_id, client=CLIENT)

    assert again.status == "done"
    assert again.restarted is False
    assert same_network(again, done)
    assert len(space.bodies("/space/chat")) == 1


async def test_keeps_the_chat_of_a_failed_job_with_keep_chats(
    keeping_jobs: Jobs, space: FakeSpace, *, clock: Clock, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await keeping_jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds + 1

    with pytest.raises(JobFailedError, match=r"^The space did not finish in time\.$"):
        await keeping_jobs.get(running.job_id, client=CLIENT)

    assert space.deleted == []


async def test_keeps_the_chat_of_a_cancelled_job_with_keep_chats(
    keeping_jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    task = asyncio.create_task(keeping_jobs.start(ADA, to_end=True, client=CLIENT))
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
    _ = await keeping_jobs.start(ADA, to_end=False, client=CLIENT)

    [chat] = space.bodies("/space/chat")
    assert chat["visible"] is True


@pytest.mark.parametrize(
    ("issued", "expires"),
    [
        pytest.param(
            datetime(2026, 12, 15, 10, tzinfo=ZURICH),
            datetime(2026, 12, 17, tzinfo=ZURICH),
            id="tuesday to wednesday's end",
        ),
        pytest.param(
            datetime(2026, 12, 18, 23, 59, tzinfo=ZURICH),
            datetime(2026, 12, 22, tzinfo=ZURICH),
            id="friday to monday's end",
        ),
        pytest.param(
            datetime(2026, 12, 19, 10, tzinfo=ZURICH),
            datetime(2026, 12, 22, tzinfo=ZURICH),
            id="saturday to monday's end",
        ),
        pytest.param(
            datetime(2027, 3, 26, 10, tzinfo=ZURICH),
            datetime(2027, 3, 30, tzinfo=ZURICH),
            id="over the switch to summer time",
        ),
    ],
)
def test_keeps_a_job_until_the_end_of_the_next_business_day(
    issued: datetime, expires: datetime
) -> None:
    handles = Handles(HANDLE_KEY, business_days=1, timezone=ZURICH)

    assert handles.expires_at(issued.timestamp()) == expires.timestamp()


def test_keeps_a_job_for_as_many_business_days_as_set() -> None:
    friday = datetime(2026, 12, 18, 10, tzinfo=ZURICH).timestamp()

    expires = Handles(HANDLE_KEY, business_days=3, timezone=ZURICH).expires_at(friday)

    assert expires == datetime(2026, 12, 24, tzinfo=ZURICH).timestamp()


def test_counts_the_business_days_in_the_time_zone_set() -> None:
    # Tuesday 23:30 in Zurich is already Wednesday in Tokyo.
    tuesday_night = datetime(2026, 12, 15, 23, 30, tzinfo=ZURICH).timestamp()
    tokyo = ZoneInfo("Asia/Tokyo")

    expires = Handles(HANDLE_KEY, business_days=1, timezone=tokyo).expires_at(tuesday_night)

    assert expires == datetime(2026, 12, 18, tzinfo=tokyo).timestamp()


async def test_refuses_a_job_id_past_the_end_of_the_business_day_after_its_request(
    jobs: Jobs, *, clock: Clock, space: FakeSpace
) -> None:
    """However often it was sealed again since, as every get_job does."""
    state = JobState(
        request=ADA,
        chat_id="chat_1",
        user_id="user_fake",
        client_key=CLIENT.key,
        started_at=clock.now,
        # Thursday: kept until Monday's end.
        issued_at=clock.now - 5 * DAY,
        progress_id="progress-1",
    )

    with pytest.raises(UnknownJobError):
        await jobs.get(fake_handles(HANDLE_KEY).seal(state), client=CLIENT)

    assert space.requests == []


def test_opens_a_network_s_job_id_from_before_and_drops_its_countries() -> None:
    request = ResearchNetwork(client="cw-ab12cd")

    earlier = ResearchNetwork.model_validate({**request.model_dump(), "coverage": ["Examplestan"]})

    assert earlier == request
    assert "Examplestan" not in build_request(NETWORK_PROMPT, earlier)


def test_opens_a_lead_s_job_id_from_before_and_drops_its_words() -> None:
    request = ResearchLead(
        network=NetworkSource(
            content_id="cont_1",
            client_id="cw-ab12cd",
            user_id="user_fake",
            client_key=CLIENT.key,
            issued_at=0,
        ),
        lead="cn-0123456789ab",
    )

    earlier = ResearchLead.model_validate({**request.model_dump(), "focus": "the sale"})

    assert earlier == request
    assert "the sale" not in build_request(NETWORK_PROMPT, earlier)


async def test_gives_no_network_id_once_a_lead_s_network_has_expired(
    jobs: Jobs, *, clock: Clock, space: FakeSpace
) -> None:
    network = NetworkSource(
        content_id="cont_1",
        client_id="cw-ab12cd",
        user_id="user_fake",
        client_key=CLIENT.key,
        issued_at=clock.now - DAY,
    )
    clock.now = fake_handles(HANDLE_KEY).expires_at(network.issued_at) - 2
    space.answer = answer(LEAD_BLOCK)
    space.hold = True
    running = await jobs.start(
        ResearchLead(network=network, lead="cn-0123456789ab"), to_end=False, client=CLIENT
    )
    clock.now += 4
    space.hold = False

    done = await jobs.get(running.job_id, client=CLIENT)

    assert done.network is not None
    assert done.network.network_id is None
    assert "no map to show" in done.next_step


async def test_ends_a_job_id_and_its_network_after_the_first_request_s_time_despite_a_restart(
    jobs: Jobs, *, clock: Clock, space: FakeSpace
) -> None:
    done = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.deleted.append("chat_1")
    clock.now = fake_handles(HANDLE_KEY).expires_at(clock.now) - 400
    again = await jobs.get(done.job_id, client=CLIENT)
    assert again.network is not None
    assert again.network.network_id is not None
    clock.now += 401

    with pytest.raises(UnknownJobError):
        await jobs.get(again.job_id, client=CLIENT)
    with pytest.raises(UnknownJobError):
        _ = jobs.network(again.network.network_id, client=CLIENT)
    assert again.restarted is True
    await jobs.sweep()
    assert space.deleted == ["chat_1", "chat_2"]


async def test_follows_a_lead_s_research_past_the_expiry_of_its_network(
    jobs: Jobs, *, clock: Clock, space: FakeSpace
) -> None:
    network = NetworkSource(
        content_id="cont_1",
        client_id="cw-ab12cd",
        user_id="user_fake",
        client_key=CLIENT.key,
        issued_at=clock.now - DAY,
    )
    clock.now = fake_handles(HANDLE_KEY).expires_at(network.issued_at) - 2
    space.hold = True
    running = await jobs.start(
        ResearchLead(network=network, lead="cn-0123456789ab"), to_end=False, client=CLIENT
    )
    clock.now += 4

    still = await jobs.get(running.job_id, client=CLIENT)

    assert still.status == "running"
