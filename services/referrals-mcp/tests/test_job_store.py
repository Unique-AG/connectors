"""How jobs lease the pool users and keep their chats on record: leases spread over the users,
held to the client's cap and the server's, ended when a run ends or its time is up, and chats
deleted by the sweep once due.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from datetime import datetime
from datetime import UTC

import httpx2
import pytest

from referrals_mcp.contexts import ClientScope
from referrals_mcp.contexts import JobFailedError
from referrals_mcp.contexts import Jobs
from referrals_mcp.contexts import JobStatus
from referrals_mcp.contexts import NetworkSettings
from referrals_mcp.contexts import UnknownJobError
from referrals_mcp.contexts.jobs.jobs import TooManyJobsError
from referrals_mcp.contexts.networks import ask_network
from referrals_mcp.contexts.networks import ResearchLead
from referrals_mcp.contexts.networks import ResearchNetwork
from referrals_mcp.contexts.space_chat import create_chat
from referrals_mcp.persistence import JobRecord
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import UpstreamSettings
from tests.calls import MAY_WORK
from tests.calls import no_result_reasons
from tests.calls import WILL_FAIL
from tests.network_data import answer
from tests.network_data import CHOICE_BLOCK
from tests.network_data import DONE_BLOCK
from tests.offline_server import fake_job_settings
from tests.offline_server import fake_network_settings
from tests.offline_server import fake_persistence
from tests.offline_server import FakeSpace
from tests.test_jobs import ADA
from tests.test_jobs import CLIENT
from tests.test_jobs import Clock
from tests.test_jobs import DAY
from tests.test_jobs import new_jobs
from tests.test_jobs import Pool

OTHER = ClientScope(key="client-key-b", max_running_jobs=None)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def pool(upstream_settings: UpstreamSettings, space: FakeSpace) -> AsyncIterator[Pool]:
    async with open_upstream(upstream_settings, space.transport()) as opened:
        yield Pool(upstreams=opened, store=fake_persistence().job_store)


@pytest.fixture
def network_settings() -> NetworkSettings:
    return fake_network_settings()


@pytest.fixture
def jobs(pool: Pool, clock: Clock) -> Jobs:
    """Jobs whose three pool users run one job each."""
    return single_jobs(pool, clock)


def single_jobs(pool: Pool, clock: Clock) -> Jobs:
    return new_jobs(
        pool, clock, settings=fake_job_settings().model_copy(update={"max_jobs_per_user": 1})
    )


def opened_as(space: FakeSpace) -> list[str]:
    """The pool user each chat was opened as, in order."""
    return [
        request.headers["x-user-id"]
        for request in space.requests
        if request.method == "POST" and request.url.path == "/space/chat"
    ]


def at(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%d %H:%M UTC")


async def reserve(pool: Pool, clock: Clock) -> JobRecord:
    """Reserves a lease as a job does before it opens its chat."""
    job = await pool.store.reserve_lease(
        users=pool.upstreams.pool,
        per_user=1,
        client_key=CLIENT.key,
        client_cap=None,
        now=clock.now,
    )
    assert isinstance(job, JobRecord)
    return job


async def test_spreads_jobs_so_every_user_runs_one_before_any_runs_two(
    pool: Pool, clock: Clock, space: FakeSpace
) -> None:
    jobs = new_jobs(pool, clock)
    space.hold = True

    for _ in range(5):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)

    assert opened_as(space) == [
        "user_fake",
        "user_fake_2",
        "user_fake_3",
        "user_fake",
        "user_fake_2",
    ]


async def test_makes_every_call_of_a_job_as_the_user_it_leased(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False

    done = await jobs.start(ADA, to_end=False, client=CLIENT)

    assert done.status == "done"
    assert {
        request.headers["x-user-id"]
        for request in space.requests
        if "chat_2" in request.url.path or b"chat_2" in request.content
    } == {"user_fake_2"}


async def test_refuses_a_job_once_every_user_runs_its_most_saying_when_the_oldest_started(
    jobs: Jobs, clock: Clock, space: FakeSpace
) -> None:
    space.hold = True
    first = clock.now
    for client in (OTHER, CLIENT, CLIENT):
        _ = await jobs.start(ADA, to_end=False, client=client)
        clock.now += 600

    with pytest.raises(TooManyJobsError) as refused:
        await jobs.start(ADA, to_end=False, client=CLIENT)

    assert str(refused.value) == (
        "This server already runs, across the organisations it serves, as many researches as "
        "it may at once (3). A research takes 30 minutes to 2 hours, or a few minutes for the "
        f"news, and the oldest of these started at {at(first)}. Nothing is queued: try again "
        "once one of them has finished."
    )
    assert len(space.bodies("/space/chat")) == 3


async def test_refuses_a_client_past_its_own_cap_while_another_client_still_starts(
    jobs: Jobs, clock: Clock, space: FakeSpace
) -> None:
    capped = ClientScope(key="client-key-capped", max_running_jobs=1)
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, client=OTHER)
    clock.now += 600
    own = clock.now
    _ = await jobs.start(ADA, to_end=False, client=capped)

    with pytest.raises(TooManyJobsError) as refused:
        await jobs.start(ADA, to_end=False, client=capped)
    other = await jobs.start(ADA, to_end=False, client=OTHER)

    assert str(refused.value) == (
        "Your organisation already runs as many researches as it may at once (1). A research "
        "takes 30 minutes to 2 hours, or a few minutes for the news, and the oldest of these "
        f"started at {at(own)}. Nothing "
        "is queued: try again once one of them has finished."
    )
    assert other.status == "running"


async def test_frees_a_job_s_lease_once_it_ends(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    for _ in range(2):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False
    done = await jobs.get(running.job_id, client=CLIENT)

    after = await jobs.start(ADA, to_end=False, client=CLIENT)

    assert done.status == "done"
    assert after.status == "done"
    assert opened_as(space)[-1] == "user_fake"


async def test_keeps_the_leases_through_a_restart(
    pool: Pool, clock: Clock, space: FakeSpace
) -> None:
    space.hold = True
    for _ in range(3):
        _ = await single_jobs(pool, clock).start(ADA, to_end=False, client=CLIENT)

    with pytest.raises(TooManyJobsError):
        await single_jobs(pool, clock).start(ADA, to_end=False, client=CLIENT)


async def test_frees_the_place_of_a_run_the_sweep_sees_ended_and_keeps_its_result(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    first = await jobs.start(ADA, to_end=False, client=CLIENT)
    for _ in range(2):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False

    await jobs.sweep()
    fourth = await jobs.start(ADA, to_end=False, client=CLIENT)
    collected = await jobs.get(first.job_id, client=CLIENT)

    assert fourth.status == "done"
    assert collected.status == "done"
    assert space.deleted == []


async def test_frees_the_place_of_a_job_once_it_reads_the_answer(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    first = await jobs.start(ADA, to_end=False, client=CLIENT)
    for _ in range(2):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False
    _ = await jobs.get(first.job_id, client=CLIENT)
    space.hold = True

    fourth = await jobs.start(ADA, to_end=False, client=CLIENT)

    assert fourth.status == "running"
    assert space.deleted == []


async def test_deletes_a_failed_job_s_chat_at_the_next_sweep_when_it_could_not_be_deleted(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.poll_errors = [422]
    space.delete_errors = [422, 422]
    with pytest.raises(JobFailedError):
        await jobs.start(ADA, to_end=False, client=CLIENT)
    assert space.deleted == []

    await jobs.sweep()

    assert space.deleted == ["chat_1"]


async def test_gives_a_failed_job_s_error_while_its_chat_could_not_be_deleted(
    jobs: Jobs, space: FakeSpace, *, pool: Pool, clock: Clock
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.poll_errors = [422]
    space.delete_errors = [422, 422]
    with pytest.raises(JobFailedError):
        await jobs.get(running.job_id, client=CLIENT)
    space.hold = False

    with pytest.raises(JobFailedError, match=WILL_FAIL):
        await single_jobs(pool, clock).get(running.job_id, client=CLIENT)

    assert space.deleted == []


@pytest.mark.parametrize("status", [401, 502])
async def test_keeps_a_finished_job_s_answer_when_a_later_read_of_its_chat_fails(
    jobs: Jobs,
    space: FakeSpace,
    *,
    clock: Clock,
    network_settings: NetworkSettings,
    status: int,
) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds + 1
    space.poll_errors = [status]

    again = await jobs.get(finished.job_id, client=CLIENT)

    assert again.status == "done"
    assert space.deleted == []


async def test_forgets_why_a_job_failed_once_its_job_id_expires(
    jobs: Jobs, space: FakeSpace, *, pool: Pool, clock: Clock
) -> None:
    space.poll_errors = [422]
    with pytest.raises(JobFailedError):
        await jobs.start(ADA, to_end=False, client=CLIENT)
    await jobs.sweep()
    assert await pool.store.failure("chat_1") == "error from Unique"
    clock.now += 30 * 24 * 3600

    await jobs.sweep()

    assert await pool.store.failure("chat_1") is None


async def test_deletes_a_finished_job_s_chat_once_its_job_id_expires(
    jobs: Jobs, *, clock: Clock, space: FakeSpace
) -> None:
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now = jobs._handles.expires_at(clock.now) - 1
    await jobs.sweep()
    assert space.deleted == []
    clock.now += 2

    await jobs.sweep()

    assert space.deleted == ["chat_1"]
    with pytest.raises(UnknownJobError):
        await jobs.get(finished.job_id, client=CLIENT)


async def test_frees_the_place_of_a_run_that_ended_on_a_block_the_models_cannot_read(
    jobs: Jobs, space: FakeSpace
) -> None:
    """And sweeps the other jobs: its job fails on its next call."""
    space.hold = True
    for _ in range(3):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.answer = {
        "text": '```json\n{"unexpected": true}\n```',
        "completedAt": "2026-12-15T10:00:00Z",
    }
    space.hold = False

    await jobs.sweep()
    space.hold = True

    assert (await jobs.start(ADA, to_end=False, client=CLIENT)).status == "running"


async def test_keeps_the_place_of_a_run_whose_answer_its_job_still_has_to_finish(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.answers = [{"text": "No block yet.", "completedAt": "2026-12-15T10:00:00Z"}]
    space.hold = True
    for _ in range(3):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False

    await jobs.sweep()
    space.hold = True
    for _ in range(2):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)

    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, client=CLIENT)


async def test_gives_a_finished_job_s_answer_once_its_run_time_has_passed(
    jobs: Jobs, *, clock: Clock, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    space.hold = True
    finished = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False
    await jobs.sweep()
    clock.now += network_settings.max_run_seconds + 1
    await jobs.sweep()

    again = await jobs.get(finished.job_id, client=CLIENT)

    assert again.status == "done"
    assert space.deleted == []


async def test_keeps_the_answer_of_a_run_that_ended_after_the_last_sweep_before_its_time_ran_out(
    jobs: Jobs, *, clock: Clock, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    await jobs.sweep()
    space.hold = False
    clock.now += network_settings.max_run_seconds + 1

    await jobs.sweep()
    done = await jobs.get(running.job_id, client=CLIENT)

    assert done.status == "done"
    assert space.deleted == []


async def test_frees_the_lease_of_a_chat_the_sweep_finds_gone(jobs: Jobs, space: FakeSpace) -> None:
    space.hold = True
    for _ in range(3):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.deleted.append("chat_2")

    await jobs.sweep()

    assert (await jobs.start(ADA, to_end=False, client=CLIENT)).status == "running"
    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, client=CLIENT)


async def test_keeps_the_lease_of_a_job_whose_chat_could_not_be_deleted_for_the_sweep(
    jobs: Jobs, *, clock: Clock, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    space.message_errors = [422]
    space.delete_errors = [500, 500]
    with pytest.raises(JobFailedError):
        await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = True
    for _ in range(2):
        clock.now += 1
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, client=CLIENT)

    clock.now += network_settings.max_run_seconds + 1
    await jobs.sweep()

    assert space.deleted == ["chat_1", "chat_2", "chat_3"]
    assert (await jobs.start(ADA, to_end=False, client=CLIENT)).status == "running"


async def test_deletes_the_chat_of_a_job_that_failed_to_start_at_the_next_sweep(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.message_errors = [422]
    space.delete_errors = [500, 500]
    with pytest.raises(JobFailedError):
        await jobs.start(ADA, to_end=False, client=CLIENT)
    assert space.deleted == []

    await jobs.sweep()

    assert space.deleted == ["chat_1"]


async def test_sweeps_a_run_past_its_time_as_its_user_and_fails_its_job(
    jobs: Jobs,
    *,
    clock: Clock,
    space: FakeSpace,
    network_settings: NetworkSettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    space.hold = True
    overdue = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += 2
    _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds - 1
    await jobs.sweep()
    assert space.deleted == ["chat_1"]

    with pytest.raises(JobFailedError, match=WILL_FAIL):
        await jobs.get(overdue.job_id, client=CLIENT)
    clock.now += 2
    await jobs.sweep()

    deletes = [request for request in space.requests if request.method == "DELETE"]
    assert [request.headers["x-user-id"] for request in deletes] == ["user_fake", "user_fake_2"]
    assert len(space.bodies("/space/chat")) == 2
    assert no_result_reasons(caplog) == [("chat_1", "timed out"), ("chat_2", "timed out")]


async def test_sweeps_the_chat_of_a_user_taken_out_of_the_pool_as_that_user(
    pool: Pool,
    *,
    clock: Clock,
    space: FakeSpace,
    upstream_settings: UpstreamSettings,
    network_settings: NetworkSettings,
) -> None:
    space.hold = True
    _ = await single_jobs(pool, clock).start(ADA, to_end=False, client=CLIENT)
    smaller = upstream_settings.model_copy(update={"user_ids": ["user_fake_2"]})
    clock.now += network_settings.max_run_seconds + 1

    async with open_upstream(smaller, space.transport()) as upstreams:
        await single_jobs(Pool(upstreams=upstreams, store=pool.store), clock).sweep()

    deletes = [request for request in space.requests if request.method == "DELETE"]
    assert [request.headers["x-user-id"] for request in deletes] == ["user_fake"]
    assert space.deleted == ["chat_1"]


async def test_records_a_job_s_chat_before_it_asks_the_question(
    upstream_settings: UpstreamSettings, *, clock: Clock, space: FakeSpace
) -> None:
    """So a server that stops in between leaves the chat on record, for the sweep to delete."""
    store = fake_persistence().job_store
    recorded_chats: list[list[str | None]] = []

    async def handle(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST" and request.url.path == "/space/message":
            recorded = await store.leases_started_before(clock.now + 1)
            recorded_chats.append([job.chat_id for job in recorded])
        return space._handle(request)

    space.hold = True
    async with open_upstream(upstream_settings, httpx2.MockTransport(handle)) as upstreams:
        jobs = single_jobs(Pool(upstreams=upstreams, store=store), clock)
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)

    assert recorded_chats == [["chat_1"]]


async def test_stops_a_job_the_sweep_forgot_while_its_chat_was_being_opened(
    upstream_settings: UpstreamSettings, *, clock: Clock, space: FakeSpace
) -> None:
    store = fake_persistence().job_store

    async def handle(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST" and request.url.path == "/space/chat":
            for job in await store.leases_started_before(clock.now + 1):
                await store.forget(job.id)
        return space._handle(request)

    async with open_upstream(upstream_settings, httpx2.MockTransport(handle)) as upstreams:
        jobs = single_jobs(Pool(upstreams=upstreams, store=store), clock)
        with pytest.raises(JobFailedError, match=r"^Starting the request took too long"):
            await jobs.start(ADA, to_end=False, client=CLIENT)

    assert space.deleted == ["chat_1"]
    assert space.bodies("/space/message") == []


async def test_forgets_no_job_as_chatless_once_it_has_recorded_its_chat(
    pool: Pool, *, clock: Clock
) -> None:
    job = await reserve(pool, clock)
    assert await pool.store.record_chat(job.id, "chat_1", at=clock.now, delete_after=clock.now)

    await pool.store.forget_chatless(clock.now + 1)

    assert [kept.chat_id for kept in await pool.store.leases_started_before(clock.now + 1)] == [
        "chat_1"
    ]


async def test_frees_the_place_of_a_chat_left_without_a_question_once_quiet_for_five_minutes(
    pool: Pool, *, clock: Clock, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    """As a server leaves the chat it opened when it stops before it asks the question, here
    one that took 200 s to open it: the 5 minutes count from when the chat was recorded.
    """
    jobs = new_jobs(
        pool, clock, network=network_settings.model_copy(update={"max_run_seconds": 3600})
    )
    job = await reserve(pool, clock)
    chat_id = await create_chat(
        pool.upstreams.of(job.user_id), ask_network(network_settings, ADA), visible=False
    )
    clock.now += 200
    await pool.store.record_chat(job.id, chat_id, at=clock.now, delete_after=clock.now + DAY)

    clock.now += 299
    await jobs.sweep()
    assert space.deleted == []
    clock.now += 2
    await jobs.sweep()

    assert space.deleted == [chat_id]
    assert await pool.store.leases_started_before(clock.now + 1) == []


async def test_forgets_a_job_that_never_opened_its_chat_once_quiet_for_five_minutes(
    pool: Pool, *, clock: Clock, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    """As a server leaves the leases it reserved when it stops before it opens their chats,
    however long a run may take.
    """
    jobs = new_jobs(
        pool,
        clock,
        network=network_settings.model_copy(update={"max_run_seconds": 3600}),
        settings=fake_job_settings().model_copy(update={"max_jobs_per_user": 1}),
    )
    for _ in range(3):
        _ = await reserve(pool, clock)
    space.hold = True

    clock.now += 299
    await jobs.sweep()
    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += 2
    await jobs.sweep()

    assert (await jobs.start(ADA, to_end=False, client=CLIENT)).status == "running"


async def test_ends_the_lease_of_a_run_past_its_time_whose_chat_could_not_be_deleted(
    jobs: Jobs,
    *,
    clock: Clock,
    space: FakeSpace,
    network_settings: NetworkSettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Its place is free for the next research, and its chat record has the sweep delete the
    chat once it can.
    """
    space.hold = True
    for _ in range(3):
        clock.now += 1
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds + 1
    space.delete_errors = [500, 500]

    await jobs.sweep()
    assert space.deleted == ["chat_2", "chat_3"]
    later = [await jobs.start(ADA, to_end=False, client=CLIENT) for _ in range(3)]
    await jobs.sweep()

    assert [job.status for job in later] == ["running"] * 3
    assert space.deleted == ["chat_2", "chat_3", "chat_1"]
    assert [
        record.__dict__.get("chat_id")
        for record in caplog.records
        if record.getMessage().startswith("Timed out a job past its run time")
    ] == ["chat_1"]


async def test_ends_the_lease_of_a_run_past_its_time_while_unique_cannot_be_reached(
    jobs: Jobs, *, clock: Clock, space: FakeSpace, network_settings: NetworkSettings
) -> None:
    """Its chat stays until its results expire, since the run may have ended with an answer."""
    started = clock.now
    space.hold = True
    for _ in range(3):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds + 1
    space.poll_errors = [500] * 10

    await jobs.sweep()
    space.poll_errors = []
    later = [await jobs.start(ADA, to_end=False, client=CLIENT) for _ in range(3)]
    await jobs.sweep()
    assert space.deleted == []
    clock.now = jobs._handles.expires_at(started) + 1
    await jobs.sweep()

    assert [job.status for job in later] == ["running"] * 3
    assert space.deleted[:3] == ["chat_1", "chat_2", "chat_3"]


async def test_fails_a_job_the_sweep_timed_out_even_once_its_answer_arrives(
    jobs: Jobs,
    *,
    pool: Pool,
    clock: Clock,
    space: FakeSpace,
    network_settings: NetworkSettings,
) -> None:
    """The sweep's timeout is the one decision, in another process too: the chat it is to
    delete gives no answer.
    """
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds + 1
    space.delete_errors = [500, 500]
    await jobs.sweep()
    space.hold = False

    with pytest.raises(JobFailedError, match=WILL_FAIL):
        await single_jobs(pool, clock).get(running.job_id, client=CLIENT)
    await jobs.sweep()

    assert space.deleted == ["chat_1"]


async def test_fails_a_job_the_sweep_timed_out_in_a_process_whose_clock_runs_behind(
    jobs: Jobs,
    *,
    pool: Pool,
    clock: Clock,
    space: FakeSpace,
    network_settings: NetworkSettings,
) -> None:
    space.hold = True
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += network_settings.max_run_seconds + 1
    space.delete_errors = [500, 500]
    await jobs.sweep()
    space.hold = False
    behind = Clock()
    behind.now = clock.now - 1

    with pytest.raises(JobFailedError, match=WILL_FAIL):
        await single_jobs(pool, behind).get(running.job_id, client=CLIENT)


async def test_keeps_the_answer_a_call_reads_while_the_sweep_stops_a_run_past_its_time(
    upstream_settings: UpstreamSettings, *, clock: Clock, space: FakeSpace
) -> None:
    store = fake_persistence().job_store
    sweeping = False

    async def handle(request: httpx2.Request) -> httpx2.Response:
        response = space._handle(request)
        if sweeping and request.method == "GET":
            # As a call that reads the run's final answer between the sweep's read and its stop.
            _ = await store.end_lease("chat_1", at=clock.now)
        return response

    space.hold = True
    async with open_upstream(upstream_settings, httpx2.MockTransport(handle)) as upstreams:
        jobs = single_jobs(Pool(upstreams=upstreams, store=store), clock)
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
        clock.now += jobs._network.max_run_seconds + 1
        sweeping = True
        await jobs.sweep()

    assert space.deleted == []


async def test_keeps_the_lease_of_a_cancelled_run_whose_chat_could_not_be_deleted(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    for _ in range(2):
        _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.delete_errors = [500, 500]
    task = asyncio.create_task(jobs.start(ADA, to_end=True, client=CLIENT))
    while len(space.bodies("/space/message")) < 3:
        await asyncio.sleep(0.001)
    _ = task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    with pytest.raises(TooManyJobsError):
        await jobs.start(ADA, to_end=False, client=CLIENT)

    assert space.deleted == []


async def test_frees_the_place_of_a_job_that_ended_without_a_result(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.answer = {"text": "No block here.", "completedAt": "2026-12-15T10:00:00Z"}
    for _ in range(3):
        with pytest.raises(JobFailedError, match=MAY_WORK):
            await jobs.start(ADA, to_end=True, client=CLIENT)
    space.answer = answer(DONE_BLOCK)

    later = await jobs.start(ADA, to_end=False, client=CLIENT)

    assert later.status == "done"


async def test_gives_another_client_nothing_of_a_job_or_its_network(
    jobs: Jobs, space: FakeSpace
) -> None:
    done = await jobs.start(ADA, to_end=False, client=CLIENT)
    assert done.network is not None
    network_id = done.network.network_id
    assert network_id is not None

    with pytest.raises(UnknownJobError) as job:
        await jobs.get(done.job_id, client=OTHER)
    with pytest.raises(UnknownJobError) as network:
        await jobs.network_people(network_id, client=OTHER, offset=0, limit=10)

    assert str(job.value).startswith("This is not a job id this server gave")
    assert str(network.value).startswith("This is not a network_id this server gave")
    assert len(space.bodies("/space/chat")) == 1


async def test_reads_a_network_s_result_file_as_the_user_that_found_it(
    jobs: Jobs, space: FakeSpace
) -> None:
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False
    done = await jobs.start(ADA, to_end=False, client=CLIENT)
    assert done.network is not None
    assert done.network.network_id is not None

    _ = await jobs.network_people(done.network.network_id, client=CLIENT, offset=0, limit=10)

    reads = [request for request in space.requests if request.url.path.endswith("/file")]
    assert [request.headers["x-user-id"] for request in reads] == ["user_fake_2"]


async def found_by_the_second_user(
    jobs: Jobs, space: FakeSpace, block: dict[str, object]
) -> JobStatus:
    """Has the second pool user answer with `block`, then keeps the first and the second user
    running a job each, so the third is the one with the fewest leases.
    """
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = False
    space.answers = [answer(block)]
    found = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = True
    _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    assert opened_as(space) == ["user_fake", "user_fake_2", "user_fake_2"]
    return found


@pytest.mark.parametrize(
    ("block", "person_id"),
    [
        pytest.param(CHOICE_BLOCK, "nc-ab12cd", id="a candidate"),
        pytest.param(CHOICE_BLOCK, "cw-cd34ef", id="a candidate researched before"),
        pytest.param(DONE_BLOCK, "cw-ab12cd", id="a network's client"),
    ],
)
async def test_researches_a_person_by_id_as_the_user_whose_answer_gave_the_id(
    pool: Pool, clock: Clock, space: FakeSpace, *, block: dict[str, object], person_id: str
) -> None:
    jobs = new_jobs(pool, clock)
    _ = await found_by_the_second_user(jobs, space, block)

    _ = await jobs.start(ResearchNetwork(client=person_id), to_end=False, client=CLIENT)

    assert opened_as(space)[-1] == "user_fake_2"


async def test_researches_a_lead_as_the_user_that_found_its_network(
    pool: Pool, clock: Clock, space: FakeSpace
) -> None:
    jobs = new_jobs(pool, clock)
    found = await found_by_the_second_user(jobs, space, DONE_BLOCK)
    assert found.network is not None
    assert found.network.network_id is not None
    network = jobs.network(found.network.network_id, client=CLIENT)

    _ = await jobs.start(
        ResearchLead(network=network, lead="cn-0123456789ab"), to_end=False, client=CLIENT
    )

    assert opened_as(space)[-1] == "user_fake_2"


async def test_refuses_an_id_no_answer_gave_the_client(jobs: Jobs, space: FakeSpace) -> None:
    _ = await jobs.start(ADA, to_end=False, client=OTHER)

    with pytest.raises(JobFailedError) as refused:
        await jobs.start(ResearchNetwork(client="cw-ab12cd"), to_end=False, client=CLIENT)

    assert str(refused.value) == (
        "No research of yours gave this id. Name the person by name and place instead, and from "
        "then on by an id the result gives."
    )
    assert len(space.bodies("/space/chat")) == 1


async def test_refuses_a_person_by_id_while_their_user_runs_its_most_though_others_are_free(
    jobs: Jobs, clock: Clock, space: FakeSpace
) -> None:
    _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    space.hold = True
    started = clock.now
    _ = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += 600

    with pytest.raises(TooManyJobsError) as refused:
        await jobs.start(ResearchNetwork(client="cw-ab12cd"), to_end=False, client=CLIENT)

    assert str(refused.value) == (
        "The researches about this person run in one place, which already runs as many "
        "researches as it may at once (1). A research takes 30 minutes to 2 hours, or a "
        f"few minutes for the news, and the oldest of these started at {at(started)}. Nothing is "
        "queued: try again once one of them has finished."
    )
    assert opened_as(space) == ["user_fake", "user_fake"]


async def test_answers_once_the_ids_its_answer_gives_are_recorded(
    jobs: Jobs, pool: Pool, space: FakeSpace, *, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = pool.store.record_people
    database_down = True

    async def record_unless_down(
        client_key: str, person_ids: Sequence[str], *, user_id: str, at: float
    ) -> None:
        if database_down:
            raise ConnectionError("the database is gone")
        await record(client_key, person_ids, user_id=user_id, at=at)

    monkeypatch.setattr(pool.store, "record_people", record_unless_down)
    space.answer = answer(CHOICE_BLOCK)
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    database_down = False

    done = await jobs.get(running.job_id, client=CLIENT)
    follow_up = await jobs.start(ResearchNetwork(client="nc-ab12cd"), to_end=False, client=CLIENT)

    assert (running.status, done.status, follow_up.status) == ("running", "done", "done")


async def test_answers_without_recording_its_ids_once_its_run_time_is_up(
    jobs: Jobs, pool: Pool, clock: Clock, *, space: FakeSpace, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def record_never(*_args: object, **_kwargs: object) -> None:
        raise ConnectionError("the database is gone")

    monkeypatch.setattr(pool.store, "record_people", record_never)
    space.answer = answer(CHOICE_BLOCK)
    running = await jobs.start(ADA, to_end=False, client=CLIENT)
    clock.now += 3 * 60 * 60

    done = await jobs.get(running.job_id, client=CLIENT)

    assert (running.status, done.status) == ("running", "done")
    assert done.next_step.startswith(
        "The name fits more than one person, and the candidates' ids cannot be used."
    )
    assert '{"type": "name", "first_name": ..., "last_name": ..., "location": ...}' in (
        done.next_step
    )
