"""The migrations and the job store against a real Postgres, which the other tests replace with
SQLite.
"""

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import contextmanager
import os
from pathlib import Path
import time
import uuid

from alembic import command
from alembic.config import Config
import httpx2
from mcp_configs import PostgresSettings
from pydantic import SecretStr
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.community.postgres import PostgresContainer

from referrals_mcp.persistence import JobRecord
from referrals_mcp.persistence import JobStore
from referrals_mcp.persistence import LeaseRefusal
from referrals_mcp.persistence import open_persistence
from referrals_mcp.persistence import Persistence
from referrals_mcp.persistence import PersistenceSettings
from tests.offline_server import without_env_file

_SERVICE_ROOT = Path(__file__).parent.parent
USERS = ("user_1", "user_2", "user_3")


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
    is already running, for a machine without Docker: the tests only touch the databases they
    create and drop beside it, which needs `CREATEDB`. Otherwise a container is started.
    """
    provided = os.environ.get("TEST_DB_URL")
    if provided:
        yield provided
        return
    with PostgresContainer("postgres:17-alpine", driver=None) as postgres:
        yield postgres.get_connection_url()


def _engine(url: str) -> AsyncEngine:
    settings = without_env_file(PostgresSettings, url=SecretStr(url))
    return create_async_engine(settings.connection_url)


async def _run_outside_a_transaction(server_url: str, statement: str) -> None:
    engine = _engine(server_url).execution_options(isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            _ = await connection.exec_driver_sql(statement)
    finally:
        await engine.dispose()


@contextmanager
def _new_database(server_url: str) -> Generator[str]:
    """An empty database of the test run's own, dropped on exit."""
    name = f"referrals_mcp_test_{uuid.uuid4().hex[:12]}"
    asyncio.run(
        _run_outside_a_transaction(server_url, f'CREATE DATABASE "{name}" TEMPLATE template0')
    )
    try:
        yield str(httpx2.URL(server_url).copy_with(path=f"/{name}"))
    finally:
        asyncio.run(_run_outside_a_transaction(server_url, f'DROP DATABASE "{name}" WITH (FORCE)'))


@pytest.fixture(scope="session")
def database_url(server_url: str) -> Generator[str]:
    """The migrated database the tests share."""
    with _new_database(server_url) as url, _alembic(url) as config:
        command.upgrade(config, "head")
        yield url


@pytest.fixture
async def persistence(database_url: str) -> AsyncGenerator[Persistence]:
    settings = PersistenceSettings(
        database=without_env_file(PostgresSettings, url=SecretStr(database_url))
    )
    async with open_persistence(settings) as opened:
        async with opened.database.begin() as session:
            _ = await session.execute(text("TRUNCATE jobs, credit_accounts CASCADE"))
        yield opened


def test_migrations_match_the_models_and_undo_cleanly(server_url: str) -> None:
    with _new_database(server_url) as url, _alembic(url) as config:
        command.upgrade(config, "head")
        command.check(config)
        command.downgrade(config, "base")
        command.upgrade(config, "head")


async def test_never_leases_past_the_caps_however_many_servers_ask_at_once(
    persistence: Persistence,
) -> None:
    """Two stores stand for two servers, which only the database lock keeps in step."""
    stores = [persistence.job_store, JobStore(persistence.database)]

    taken = await asyncio.gather(
        *(
            stores[number % 2].reserve_lease(
                users=USERS,
                per_user=2,
                client_key=f"client-{number % 3}",
                client_cap=None,
                now=time.time(),
            )
            for number in range(20)
        )
    )

    leases = [job for job in taken if isinstance(job, JobRecord)]
    assert len(leases) == 6
    assert sorted(job.user_id for job in leases) == sorted(USERS * 2)


async def test_refuses_a_client_past_its_cap_giving_its_oldest_start(
    persistence: Persistence,
) -> None:
    store = persistence.job_store
    first = time.time() - 600
    for offset in (0, 300):
        _ = await store.reserve_lease(
            users=USERS, per_user=2, client_key="client-a", client_cap=2, now=first + offset
        )

    refused = await store.reserve_lease(
        users=USERS, per_user=2, client_key="client-a", client_cap=2, now=time.time()
    )

    assert isinstance(refused, LeaseRefusal)
    assert refused.cap == "client"
    assert refused.oldest_started_at == pytest.approx(first)


async def test_counts_no_ended_lease_toward_a_cap(
    persistence: Persistence,
) -> None:
    store = persistence.job_store
    now = time.time()
    taken = await store.reserve_lease(
        users=["user-a"], per_user=1, client_key="client-a", client_cap=None, now=now - 60
    )
    assert isinstance(taken, JobRecord)
    await store.record_chat(taken.id, "chat_1", at=now - 60, delete_after=now + 60)
    await store.end_lease("chat_1", at=now)

    running = await store.leases_running_since(now - 3600)
    again = await store.reserve_lease(
        users=["user-a"], per_user=1, client_key="client-a", client_cap=1, now=now
    )
    ended = await store.leases_started_before(now)

    assert running == []
    assert isinstance(again, JobRecord)
    assert [job.lease_ended for job in ended] == [True]


async def test_gives_only_the_jobs_reserved_before_the_cutoff_and_forgets_them(
    persistence: Persistence,
) -> None:
    store = persistence.job_store
    now = time.time()
    old = await store.reserve_lease(
        users=USERS, per_user=2, client_key="client-a", client_cap=None, now=now - 20_000
    )
    new = await store.reserve_lease(
        users=USERS, per_user=2, client_key="client-a", client_cap=None, now=now
    )
    assert isinstance(old, JobRecord)
    assert isinstance(new, JobRecord)
    await store.record_chat(old.id, "chat_old", at=now - 20_000, delete_after=now + 60)

    expired = await store.leases_started_before(now - 14_400)
    await store.forget_by_chat("chat_old")

    assert [(job.id, job.chat_id) for job in expired] == [(old.id, "chat_old")]
    assert expired[0].started_at == pytest.approx(now - 20_000)
    remaining = await store.leases_started_before(now + 1)
    assert [job.id for job in remaining] == [new.id]
    assert remaining[0].started_at == pytest.approx(new.started_at)


async def test_gives_the_jobs_whose_chat_is_due_for_deletion(persistence: Persistence) -> None:
    store = persistence.job_store
    now = time.time()
    due = await store.reserve_lease(
        users=USERS, per_user=2, client_key="client-a", client_cap=None, now=now - 60
    )
    kept = await store.reserve_lease(
        users=USERS, per_user=2, client_key="client-a", client_cap=None, now=now - 60
    )
    assert isinstance(due, JobRecord)
    assert isinstance(kept, JobRecord)
    await store.record_chat(due.id, "chat_due", at=now - 60, delete_after=now + 3600)
    await store.record_chat(kept.id, "chat_kept", at=now - 60, delete_after=now + 3600)

    await store.delete_chat_soon("chat_due", at=now)

    assert [job.chat_id for job in await store.chats_due(now)] == ["chat_due"]


async def test_ends_a_lease_only_once(persistence: Persistence) -> None:
    store = persistence.job_store
    now = time.time()
    job = await store.reserve_lease(
        users=USERS, per_user=2, client_key="client-a", client_cap=None, now=now - 60
    )
    assert isinstance(job, JobRecord)
    await store.record_chat(job.id, "chat_1", at=now - 60, delete_after=now + 3600)

    first = await store.end_lease("chat_1", at=now - 30)
    again = await store.end_lease("chat_1", at=now)

    assert (first, again) == (True, False)
    assert [record.lease_ended for record in await store.leases_started_before(now)] == [True]
    assert await store.chats_due(now) == []


async def test_times_out_a_lease_only_while_it_is_held_and_has_its_chat_deleted(
    persistence: Persistence,
) -> None:
    store = persistence.job_store
    now = time.time()
    for chat_id in ("chat_held", "chat_ended"):
        job = await store.reserve_lease(
            users=USERS, per_user=2, client_key="client-a", client_cap=None, now=now - 60
        )
        assert isinstance(job, JobRecord)
        await store.record_chat(job.id, chat_id, at=now - 60, delete_after=now + 3600)
    await store.end_lease("chat_ended", at=now - 30)

    timed_out = [await store.time_out(chat_id, at=now) for chat_id in ("chat_held", "chat_ended")]

    assert timed_out == [True, False]
    assert [job.chat_id for job in await store.chats_due(now)] == ["chat_held"]


async def test_tells_a_call_ending_a_lease_whether_the_sweep_timed_it_out_first(
    persistence: Persistence,
) -> None:
    """Whatever the call's own clock says, once a call failing the job has asked for its chat to
    be deleted later than the sweep did, and once the sweep has forgotten the job too.
    """
    store = persistence.job_store
    now = time.time()
    for chat_id in ("chat_running", "chat_answered", "chat_timed_out", "chat_forgotten"):
        job = await store.reserve_lease(
            users=USERS, per_user=4, client_key="client-a", client_cap=None, now=now - 60
        )
        assert isinstance(job, JobRecord)
        await store.record_chat(job.id, chat_id, at=now - 60, delete_after=now + 3600)
    await store.end_lease("chat_answered", at=now - 30)
    for chat_id in ("chat_timed_out", "chat_forgotten"):
        assert await store.time_out(chat_id, at=now + 10)
    await store.delete_chat_soon("chat_timed_out", at=now + 20)
    await store.forget_by_chat("chat_forgotten")

    outcomes = [
        await store.end_lease_with_answer(chat_id, at=now)
        for chat_id in ("chat_running", "chat_answered", "chat_timed_out", "chat_forgotten")
    ]

    assert outcomes == ["ended", "ended before", "timed out", "gone"]


async def test_keeps_the_first_drawing_of_a_lead_s_job(persistence: Persistence) -> None:
    store = persistence.job_store
    now = time.time()
    job = await store.reserve_lease(
        users=USERS, per_user=4, client_key="client-a", client_cap=None, now=now
    )
    assert isinstance(job, JobRecord)
    await store.record_chat(job.id, "chat_lead", at=now, delete_after=now + 3600)

    first = await store.keep_drawing("chat_lead", "2026-12-16T09:00:00+00:00")
    second = await store.keep_drawing("chat_lead", "2026-12-16T09:07:00+00:00")

    assert first == second == "2026-12-16T09:00:00+00:00"
    assert await store.drawing("chat_lead") == "2026-12-16T09:00:00+00:00"
    assert await store.keep_drawing("chat_forgotten", "2026-12-16T09:00:00+00:00") is None


async def test_keeps_each_person_id_with_the_user_that_gave_it_last_for_its_client_alone(
    persistence: Persistence,
) -> None:
    store = persistence.job_store
    now = time.time()
    await store.record_people("client-a", ["nc-ab12cd", "cw-ab12cd"], user_id="user_1", at=now)
    await store.record_people("client-a", ["cw-ab12cd", "cw-ab12cd"], user_id="user_2", at=now)

    assert await store.person_user("client-a", "nc-ab12cd") == "user_1"
    assert await store.person_user("client-a", "cw-ab12cd") == "user_2"
    assert await store.person_user("client-b", "cw-ab12cd") is None


async def test_neither_overspends_nor_loses_credits_however_many_calls_and_payments_meet(
    persistence: Persistence,
) -> None:
    store = persistence.credit_store
    await asyncio.gather(
        *(store.open_account("account", balance=1000, self_registered=False) for _ in range(5))
    )
    top_up = await store.begin_top_up(
        "account", bought=500, amount=500, currency="chf", recharge_below=None, now=time.time()
    )

    async def pay() -> bool:
        completed = await store.complete_top_up(top_up.id, customer=None, payment_method=None)
        return completed is not None

    paid = await asyncio.gather(*(pay() for _ in range(5)))
    spent = await asyncio.gather(
        *(
            store.spend("account", 100, charge_id=f"charge-{number}", now=time.time())
            for number in range(20)
        )
    )

    assert sum(paid) == 1
    assert sum(account is not None for account in spent) == 15
    account = await store.account("account")
    assert account is not None
    assert account.balance == 0


async def test_gives_a_charge_back_once_however_many_servers_close_it(
    persistence: Persistence,
) -> None:
    store = persistence.credit_store
    now = time.time()
    await store.open_account("account", balance=1000, self_registered=False)
    for number in range(10):
        _ = await store.spend("account", 100, charge_id=f"charge-{number}", now=now)

    opened = await store.charges_opened_before(now + 1)
    _ = await asyncio.gather(
        *(store.close_charge(charge, give_back=True) for charge in opened for _ in range(4))
    )

    assert len(opened) == 10
    assert await store.charges_opened_before(now + 1) == []
    account = await store.account("account")
    assert account is not None
    assert account.balance == 1000


async def test_servers_that_recharge_at_once_begin_one_top_up_and_give_an_old_one_up(
    persistence: Persistence,
) -> None:
    store = persistence.credit_store
    now = time.time()
    await store.open_account("account", balance=0, self_registered=False)
    bought = await store.begin_top_up(
        "account", bought=500, amount=500, currency="chf", recharge_below=900, now=now
    )
    assert await store.complete_top_up(bought.id, customer="cus_1", payment_method="pm_1")

    async def recharge(at: float) -> str | None:
        begun = await store.begin_recharge(
            "account", needed=0, currency="chf", max_per_day=5, now=at
        )
        return None if begun is None else begun.top_up.id

    begun = await asyncio.gather(*(recharge(now) for _ in range(8)))
    late = await recharge(now + 23.5 * 3600)

    assert len(set(begun)) == 1
    assert begun[0] is not None
    assert late is None
    account = await store.account("account")
    assert account is not None
    assert account.recharge_refused


async def test_payments_that_meet_each_give_the_customer_they_replaced(
    persistence: Persistence,
) -> None:
    store = persistence.credit_store
    await store.open_account("account", balance=0, self_registered=False)

    async def pay(customer: str) -> str | None:
        top_up = await store.begin_top_up(
            "account", bought=5, amount=5, currency="chf", recharge_below=9, now=time.time()
        )
        completed = await store.complete_top_up(
            top_up.id, customer=customer, payment_method=f"pm_{customer}"
        )
        assert completed is not None
        return completed.replaced_customer

    customers = {f"cus_{number}" for number in range(8)}
    replaced = await asyncio.gather(*(pay(customer) for customer in customers))

    account = await store.account("account")
    assert account is not None
    # Every customer but the one kept is given once, and the first payment replaced none.
    assert sorted(map(str, replaced)) == sorted(
        map(str, (customers - {account.stripe_customer}) | {None})
    )


async def test_settling_a_top_up_while_the_card_is_removed_never_deadlocks(
    persistence: Persistence,
) -> None:
    store = persistence.credit_store
    now = time.time()
    await store.open_account("account", balance=0, self_registered=False)
    for number in range(20):
        customer = f"cus_{number}"
        bought = await store.begin_top_up(
            "account", bought=5, amount=5, currency="chf", recharge_below=900, now=now
        )
        _ = await store.complete_top_up(bought.id, customer=customer, payment_method="pm")
        begun = await store.begin_recharge(
            "account", needed=0, currency="chf", max_per_day=99, now=now
        )
        assert begun is not None

        _ = await asyncio.gather(
            store.complete_top_up(begun.top_up.id, customer=customer, payment_method="pm"),
            store.fail_top_up(begun.top_up.id),
            store.forget_card("account", customer),
        )

    account = await store.account("account")
    assert account is not None
    assert account.balance == 200
