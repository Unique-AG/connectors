"""Against a real Postgres: a container, or the server `TEST_DB_URL` names."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import AbstractAsyncContextManager
from contextlib import asynccontextmanager
from contextlib import contextmanager
from datetime import datetime
from datetime import timedelta
from datetime import UTC
import os
from pathlib import Path
import time
import uuid

from alembic import command
from alembic.config import Config
import httpx2
from pydantic import SecretStr
import pytest
from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.community.postgres import PostgresContainer

from edgar_mcp.persistence import CompanyFactsEntry
from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import CompletedLoad
from edgar_mcp.persistence import create_persistence
from edgar_mcp.persistence import database_answers
from edgar_mcp.persistence import DatabaseSettings
from edgar_mcp.persistence import LoadDueRule
from edgar_mcp.persistence import open_persistence
from edgar_mcp.persistence import PacerSettings
from edgar_mcp.persistence import Persistence
from edgar_mcp.persistence import PersistenceSettings
from edgar_mcp.persistence import ResponseCacheSettings
from edgar_mcp.persistence.models import KeyValueRow
from edgar_mcp.persistence.models import SecRequestLeaseRow
from edgar_mcp.persistence.models import SecResponseRow
from edgar_mcp.shared import CachedResponse
from edgar_mcp.shared import call_deadline
from edgar_mcp.shared import SecBusyError
from edgar_mcp.upstream import open_upstream
from edgar_mcp.upstream import UpstreamSettings

_SERVICE_ROOT = Path(__file__).parent.parent


@contextmanager
def _alembic(url: str) -> Generator[Config]:
    """The configuration the chart's hook runs `alembic` with, against `url`."""
    environment_before = os.environ.copy()
    os.environ["DB_URL"] = url
    try:
        yield Config(str(_SERVICE_ROOT / "alembic.ini"))
    finally:
        os.environ.clear()
        os.environ.update(environment_before)


@pytest.fixture(scope="session")
def server_url() -> Generator[str]:
    """The Postgres server the tests make their own databases on. `TEST_DB_URL` names one that
    is already running, for a machine without Docker: the tests never touch the database it
    names, only the ones they create and drop beside it, which needs `CREATEDB`. Otherwise a
    container is started, as in CI.
    """
    provided = os.environ.get("TEST_DB_URL")
    if provided:
        yield provided
        return
    with PostgresContainer("postgres:17-alpine", driver=None) as postgres:
        yield postgres.get_connection_url()


async def _run_outside_a_transaction(server_url: str, statement: str) -> None:
    url = server_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url).execution_options(isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.exec_driver_sql(statement)
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def database_url(server_url: str) -> Generator[str]:
    """A migrated database of the test run's own, dropped on exit. The migrations must match
    the models, or `alembic check` fails here.
    """
    name = f"edgar_mcp_test_{uuid.uuid4().hex[:12]}"
    asyncio.run(_run_outside_a_transaction(server_url, f'CREATE DATABASE "{name}"'))
    url = str(httpx2.URL(server_url).copy_with(path=f"/{name}"))
    try:
        with _alembic(url) as config:
            command.upgrade(config, "head")
            command.check(config)
        yield url
    finally:
        asyncio.run(_run_outside_a_transaction(server_url, f'DROP DATABASE "{name}" WITH (FORCE)'))


type OpenPersistence = Callable[..., AbstractAsyncContextManager[Persistence]]


@pytest.fixture
def open_one(database_url: str) -> OpenPersistence:
    """Opens a `Persistence` with an engine of its own, as another process would."""

    @asynccontextmanager
    async def open_persistence_with(
        *,
        cache_max_bytes: int = 2_000_000_000,
        requests_per_second: float = 10,
        max_concurrent_requests: int = 4,
        tool_wait_seconds: float = 15,
        pool_size: int = 5,
    ) -> AsyncGenerator[Persistence]:
        settings = PersistenceSettings(
            database=DatabaseSettings(
                url=SecretStr(database_url),
                pool_size=pool_size,
                max_overflow=0,
                _env_file=None,  # pyright: ignore[reportCallIssue]
            ),
            response_cache=ResponseCacheSettings(
                max_bytes=cache_max_bytes,
                _env_file=None,  # pyright: ignore[reportCallIssue]
            ),
            # Constructed, not validated: the rate test runs above the SEC's 10 a second.
            pacer=PacerSettings.model_construct(
                requests_per_second=requests_per_second,
                max_concurrent_requests=max_concurrent_requests,
                lease_seconds=300,
                tool_wait_seconds=tool_wait_seconds,
            ),
        )
        persistence = create_persistence(settings)
        async with open_persistence(persistence):
            yield persistence

    return open_persistence_with


@pytest.fixture
async def persistence(open_one: OpenPersistence) -> AsyncGenerator[Persistence]:
    async with open_one() as persistence:
        async with persistence.database.begin() as session:
            await session.execute(
                text("TRUNCATE kv_store, sec_response_cache, sec_request_leases, company_facts")
            )
            await session.execute(
                text("UPDATE sec_pacer SET next_slot = now(), paused_until = NULL")
            )
            await session.execute(
                text(
                    "UPDATE company_facts_load SET attempt_started_at = NULL, "
                    "attempt_finished_at = NULL, attempt_error = NULL, loaded_at = NULL, "
                    "loaded_file_modified_at = NULL, companies_in_file = NULL, "
                    "companies_changed = NULL"
                )
            )
        yield persistence


async def test_the_database_answers_the_readiness_check(persistence: Persistence) -> None:
    assert await database_answers(persistence)


async def test_the_cull_deletes_only_the_expired_sign_in_state(persistence: Persistence) -> None:
    now = datetime.now(UTC)
    async with persistence.database.begin() as session:
        await session.execute(
            insert(KeyValueRow),
            [
                {
                    "collection": "c",
                    "key": "expired",
                    "value": {},
                    "expires_at": now - timedelta(1),
                },
                {
                    "collection": "c",
                    "key": "current",
                    "value": {},
                    "expires_at": now + timedelta(1),
                },
                {"collection": "c", "key": "forever", "value": {}, "expires_at": None},
            ],
        )

    await persistence.sign_in_state.cull()

    async with persistence.database() as session:
        keys = set(await session.scalars(select(KeyValueRow.key)))
    assert keys == {"current", "forever"}


@pytest.mark.usefixtures("persistence")
async def test_two_processes_keep_to_the_rate_and_the_in_flight_cap_together(
    open_one: OpenPersistence,
) -> None:
    rate, cap = 50, 4
    starts: list[float] = []
    in_flight = 0
    most_in_flight = 0
    loop = asyncio.get_running_loop()

    async def send(other: Persistence) -> None:
        nonlocal in_flight, most_in_flight
        async with other.pacer.hold("document"):
            starts.append(loop.time())
            in_flight += 1
            most_in_flight = max(most_in_flight, in_flight)
            await asyncio.sleep(0.02)
            in_flight -= 1

    async with (
        open_one(requests_per_second=rate, max_concurrent_requests=cap, tool_wait_seconds=60) as a,
        open_one(requests_per_second=rate, max_concurrent_requests=cap, tool_wait_seconds=60) as b,
    ):
        await asyncio.gather(*(send(process) for process in (a, b) for _ in range(100)))

    starts.sort()
    busiest_second = max(
        sum(1 for later in starts if start <= later < start + 1) for start in starts
    )
    assert len(starts) == 200
    # The slots are exact; the first start alone may wake a few milliseconds late.
    assert starts[-1] - starts[0] >= (len(starts) - 1) / rate - 0.02
    # The database spaces the slots exactly; the event loop's wake-ups can bunch two of them.
    assert busiest_second <= rate * 1.1
    assert most_in_flight <= cap


async def test_reclaims_the_lease_of_a_process_that_died(persistence: Persistence) -> None:
    now = datetime.now(UTC)
    async with persistence.database.begin() as session:
        await session.execute(
            insert(SecRequestLeaseRow),
            [
                {
                    "id": uuid.uuid4(),
                    "holder": "a-pod-that-died",
                    "kind": "document",
                    "started_at": now - timedelta(minutes=6),
                    "expires_at": now - timedelta(minutes=1),
                }
                for _ in range(4)
            ],
        )

    async with persistence.pacer.hold("document"), persistence.database() as session:
        holders = list(await session.scalars(select(SecRequestLeaseRow.holder)))

    assert holders != [] and "a-pod-that-died" not in holders


@pytest.mark.usefixtures("persistence")
async def test_answers_busy_while_every_lease_is_held(open_one: OpenPersistence) -> None:
    async with (
        open_one(max_concurrent_requests=1, tool_wait_seconds=0.3) as persistence,
        persistence.pacer.hold("document"),
    ):
        with pytest.raises(SecBusyError):
            async with persistence.pacer.hold("document"):
                pass


@pytest.mark.usefixtures("persistence")
async def test_waits_for_a_turn_no_longer_than_the_call_has_left(open_one: OpenPersistence) -> None:
    async with (
        open_one(max_concurrent_requests=1, tool_wait_seconds=15) as persistence,
        persistence.pacer.hold("document"),
    ):
        started = time.monotonic()
        with call_deadline(0.3), pytest.raises(SecBusyError):
            async with persistence.pacer.hold("document"):
                pass

    assert time.monotonic() - started < 2


async def test_waits_for_the_pacer_row_no_longer_than_the_call_has_left(
    persistence: Persistence,
) -> None:
    async with persistence.database.begin() as stalled:
        await stalled.execute(text("SELECT 1 FROM sec_pacer WHERE id = 1 FOR UPDATE"))
        started = time.monotonic()
        with call_deadline(0.3), pytest.raises(SecBusyError):
            async with persistence.pacer.hold("document"):
                pass
        waited = time.monotonic() - started

    async with persistence.database() as session:
        leases = list(await session.scalars(select(SecRequestLeaseRow.id)))
    assert waited < 1
    assert leases == []


@pytest.mark.usefixtures("persistence")
async def test_waits_for_a_pooled_connection_no_longer_than_the_call_has_left(
    open_one: OpenPersistence,
) -> None:
    async with open_one(pool_size=1) as persistence, persistence.database() as holding:
        await holding.connection()
        started = time.monotonic()
        with call_deadline(0.3), pytest.raises(SecBusyError):
            async with persistence.pacer.hold("document"):
                pass
        waited = time.monotonic() - started

    assert waited < 1


@pytest.mark.usefixtures("persistence")
async def test_checks_for_a_pause_after_its_slot_no_longer_than_the_call_has_left(
    open_one: OpenPersistence,
) -> None:
    async with open_one(pool_size=1, requests_per_second=2) as persistence:
        async with persistence.pacer.hold("document"):
            pass

        async def hold_the_only_connection_once_the_turn_is_taken() -> None:
            await asyncio.sleep(0.1)
            async with persistence.database() as holding:
                await holding.connection()
                await asyncio.sleep(1.5)

        holder = asyncio.create_task(hold_the_only_connection_once_the_turn_is_taken())
        with call_deadline(0.8), pytest.raises(SecBusyError):
            async with persistence.pacer.hold("document"):
                pass
        await holder


@pytest.mark.usefixtures("persistence")
@pytest.mark.parametrize("pause_seconds", [1, 60], ids=["shorter_than_the_wait", "longer"])
async def test_a_pause_set_while_a_turn_waits_for_its_slot_makes_the_call_busy(
    open_one: OpenPersistence, pause_seconds: int
) -> None:
    async with open_one(requests_per_second=1, tool_wait_seconds=5) as persistence:
        async with persistence.pacer.hold("document"):
            pass

        async def second_turn() -> None:
            async with persistence.pacer.hold("document"):
                pass

        waiting = asyncio.create_task(second_turn())
        await asyncio.sleep(0.2)
        await persistence.pacer.pause(pause_seconds)

        with pytest.raises(SecBusyError) as busy:
            await waiting

    assert 0 < busy.value.retry_after_seconds <= pause_seconds


async def test_a_pause_holds_back_every_process(
    persistence: Persistence, open_one: OpenPersistence
) -> None:
    await persistence.pacer.pause(60)

    async with open_one(tool_wait_seconds=1) as other:
        with pytest.raises(SecBusyError) as busy:
            async with other.pacer.hold("submissions"):
                pass

    assert 55 < busy.value.retry_after_seconds <= 60


async def test_caches_an_answer_gzipped_until_it_expires(persistence: Persistence) -> None:
    body = b'{"name": "Apple Inc."}' * 100
    fetched = datetime.now(UTC)
    answer = CachedResponse(body=body, content_type="application/json", fetched_at=fetched)

    await persistence.response_cache.put("https://a", answer, kind="submissions", ttl_seconds=60)
    await persistence.response_cache.put("https://b", answer, kind="submissions", ttl_seconds=-1)

    assert await persistence.response_cache.get("https://a") == answer
    assert await persistence.response_cache.get("https://b") is None
    async with persistence.database() as session:
        stored = await session.scalar(
            select(SecResponseRow.size_bytes).where(SecResponseRow.key == "https://a")
        )
    assert stored is not None and stored < len(body) / 10


async def test_the_cull_keeps_the_most_recently_used_answers_within_the_size(
    open_one: OpenPersistence, persistence: Persistence
) -> None:
    now = datetime.now(UTC)
    answer = CachedResponse(body=bytes(range(256)) * 4, content_type="text/html", fetched_at=now)
    for key in ("https://old", "https://new", "https://expired"):
        await persistence.response_cache.put(
            key, answer, kind="document", ttl_seconds=-1 if key.endswith("expired") else 60
        )
    async with persistence.database.begin() as session:
        await session.execute(
            text(
                "UPDATE sec_response_cache SET last_used_at = now() - interval '1 hour' "
                "WHERE key = 'https://old'"
            )
        )
        one_body = await session.scalar(select(SecResponseRow.size_bytes).limit(1))
    assert one_body is not None

    async with open_one(cache_max_bytes=one_body) as small:
        await small.response_cache.cull()

    async with persistence.database() as session:
        keys = set(await session.scalars(select(SecResponseRow.key)))
    assert keys == {"https://new"}


def facts_entry(cik: int, name: str, date: datetime) -> CompanyFactsEntry:
    return CompanyFactsEntry(
        cik=cik, entity_name=name, zip_entry_date=date, json_bytes=10, body=b"gzipped"
    )


async def test_stores_company_facts_and_their_entry_dates(persistence: Persistence) -> None:
    first, second = datetime(2026, 11, 6, 16, 31, 56), datetime(2026, 11, 29, 9, 0, 0)
    store = persistence.company_facts

    await store.upsert([facts_entry(320193, "Apple Inc.", first), facts_entry(1, "Old", first)])
    await store.upsert([facts_entry(320193, "Apple Inc.", second)])

    assert await store.entry_dates() == {320193: second, 1: first}


DUE = LoadDueRule(
    no_load_since=datetime(2026, 11, 30, 8, 30, tzinfo=UTC),
    no_attempt_since=datetime(2026, 11, 30, 8, 0, tzinfo=UTC),
)
STARTED = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
COMPLETED = CompletedLoad(
    loaded_file_modified_at=datetime(2026, 11, 29, 6, 12, tzinfo=UTC),
    companies_in_file=20629,
    companies_changed=312,
)


async def test_records_a_claimed_load_and_its_completion(persistence: Persistence) -> None:
    store = persistence.company_facts

    assert await store.last_load() == CompanyFactsLoad()
    assert await store.claim_load(DUE, started_at=STARTED)
    await store.finish_load(COMPLETED, started_at=STARTED)

    last_load = await store.last_load()
    assert last_load.model_dump(exclude={"attempt_finished_at"}) == {
        "attempt_started_at": STARTED,
        "attempt_error": None,
        "loaded_at": STARTED,
        "loaded_file_modified_at": COMPLETED.loaded_file_modified_at,
        "companies_in_file": 20629,
        "companies_changed": 312,
    }
    assert last_load.attempt_finished_at is not None


async def test_one_process_claims_a_due_load(
    persistence: Persistence, open_one: OpenPersistence
) -> None:
    async with open_one() as other:
        claims = await asyncio.gather(
            persistence.company_facts.claim_load(DUE, started_at=STARTED),
            other.company_facts.claim_load(DUE, started_at=STARTED + timedelta(seconds=1)),
        )

    assert sorted(claims) == [False, True]


async def test_claims_no_load_once_one_loaded_since_the_recompile(
    persistence: Persistence,
) -> None:
    store = persistence.company_facts
    assert await store.claim_load(DUE, started_at=STARTED)
    await store.finish_load(COMPLETED, started_at=STARTED)
    next_hour = DUE.model_copy(update={"no_attempt_since": STARTED + timedelta(hours=1)})

    assert not await store.claim_load(next_hour, started_at=STARTED + timedelta(hours=1))


async def test_records_the_end_of_an_attempt_only_under_its_own_claim(
    persistence: Persistence,
) -> None:
    store = persistence.company_facts
    later = STARTED + timedelta(hours=1)
    assert await store.claim_load(DUE, started_at=STARTED)
    taken_over = DUE.model_copy(update={"no_attempt_since": later})
    assert await store.claim_load(taken_over, started_at=later)

    await store.fail_load("TimeoutError", started_at=STARTED)

    last_load = await store.last_load()
    assert (
        last_load.attempt_started_at,
        last_load.attempt_finished_at,
        last_load.attempt_error,
    ) == (later, None, None)


@pytest.mark.usefixtures("persistence")
async def test_the_companyfacts_download_frees_its_turn_while_the_body_streams(
    open_one: OpenPersistence, tmp_path: Path
) -> None:
    first_chunk_sent, finish = asyncio.Event(), asyncio.Event()

    async def body() -> AsyncGenerator[bytes]:
        yield b"first"
        first_chunk_sent.set()
        await finish.wait()
        yield b"last"

    sec = httpx2.MockTransport(lambda _: httpx2.Response(200, content=body()))
    settings = UpstreamSettings(
        user_agent="Example Inc. admin@example.com",
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )
    destination = tmp_path / "companyfacts.zip"
    async with (
        open_one(max_concurrent_requests=1, tool_wait_seconds=0.5) as persistence,
        open_upstream(
            settings, sec, cache=persistence.response_cache, pacer=persistence.pacer
        ) as upstream,
    ):
        download = asyncio.create_task(upstream.download_companyfacts(destination))
        await first_chunk_sent.wait()
        async with persistence.pacer.hold("document"):
            assert not download.done()
        finish.set()
        await download

    assert destination.read_bytes() == b"firstlast"
