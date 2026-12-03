"""Races that only Postgres runs as they run in production: SQLite takes one writer at a time."""

import asyncio
from collections.abc import AsyncGenerator
import time
from typing import cast

from pydantic import SecretStr
import pytest
from sqlalchemy import text

from morningstar_mcp.persistence import Persistence
from morningstar_mcp.shared import IssuedToken
from morningstar_mcp.shared import PendingSignIn
from morningstar_mcp.shared import UpstreamToken
from morningstar_mcp.shared import UserSignIn
from tests.postgres import open_postgres_persistence


@pytest.fixture
async def postgres(postgres_url: str) -> AsyncGenerator[Persistence]:
    async with open_postgres_persistence(postgres_url) as persistence:
        yield persistence


def first_pair(family_id: str) -> IssuedToken:
    return IssuedToken(
        id=f"token-{family_id}",
        family_id=family_id,
        client_id="client",
        scopes="",
        resource=None,
        subject="ada",
        access_token_expires_at=100,
        refresh_token_expires_at=100,
    )


def sign_in(token: str) -> UserSignIn:
    return UserSignIn(
        username="ada",
        password=None,
        token=UpstreamToken(value=SecretStr(token), expires_at=3600),
    )


async def until_a_session_waits_on_a_lock(persistence: Persistence) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        async with persistence.database() as session:
            waiting = cast(
                int,
                await session.scalar(
                    text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'")
                ),
            )
        if waiting:
            return
        await asyncio.sleep(0.02)
    pytest.fail("no session waited on the lock")


async def test_a_code_replayed_at_once_still_revokes_the_pair_its_first_exchange_issued(
    postgres: Persistence,
) -> None:
    store = postgres.auth
    await store.save_client(client_id="client", registration="{}", now=0)
    for round_ in range(20):
        request_id, code = f"request-{round_}", f"code-{round_}"
        await store.save_pending_sign_in(
            PendingSignIn(
                request_id=request_id,
                client_id="client",
                scopes="",
                code_challenge="challenge",
                redirect_uri="http://localhost:6274/callback",
                redirect_uri_provided_explicitly=True,
                state=None,
                resource=None,
                expires_at=100,
            )
        )
        await store.complete_sign_in(
            request_id, code=code, subject="ada", code_expires_at=100, now=0
        )

        exchanged = await asyncio.gather(
            *(
                store.exchange_authorization_code(
                    code,
                    first_pair(f"{round_}-{attempt}"),
                    access_hash=f"a-{round_}-{attempt}",
                    refresh_hash=f"r-{round_}-{attempt}",
                    now=10,
                )
                for attempt in range(2)
            )
        )

        assert sorted(exchanged) == [False, True]
        winner = await store.get_token_by_access_hash(f"a-{round_}-{exchanged.index(True)}")
        assert winner is not None
        assert winner.revoked_at == 10


async def test_a_sign_in_saved_while_the_purge_deletes_its_row_is_kept(
    postgres: Persistence,
) -> None:
    store = postgres.auth
    subject = await store.save_sign_in(sign_in("old"), now=0)

    async with postgres.database.begin() as purge:
        await purge.execute(
            text("DELETE FROM mcp_auth_credentials WHERE id = :id"), {"id": subject}
        )
        saving = asyncio.create_task(store.save_sign_in(sign_in("new"), now=10))
        await until_a_session_waits_on_a_lock(postgres)

    kept = await store.get_sign_in(await saving)
    assert kept is not None
    assert kept.token.value.get_secret_value() == "new"
