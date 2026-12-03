"""Races that only Postgres runs as they run in production: SQLite takes one writer at a time."""

import asyncio
from collections.abc import AsyncGenerator
import time
from typing import cast

from pydantic import SecretStr
import pytest
from sqlalchemy import text

from morningstar_mcp.persistence import Persistence
from morningstar_mcp.persistence.auth.tables import TokenRow
from morningstar_mcp.shared import IssuedToken
from morningstar_mcp.shared import PendingSignIn
from morningstar_mcp.shared import UpstreamToken
from morningstar_mcp.shared import UserSignIn
from tests.postgres import open_postgres_persistence


@pytest.fixture
async def postgres(postgres_url: str) -> AsyncGenerator[Persistence]:
    async with open_postgres_persistence(postgres_url) as persistence:
        yield persistence


def first_pair(family_id: str, subject: str) -> IssuedToken:
    return IssuedToken(
        id=f"token-{family_id}",
        family_id=family_id,
        client_id="client",
        scopes="",
        resource=None,
        subject=subject,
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
    ada = await store.save_sign_in(sign_in("ada"), now=0)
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
        await store.complete_sign_in(request_id, code=code, subject=ada, code_expires_at=100, now=0)

        exchanged = await asyncio.gather(
            *(
                store.exchange_authorization_code(
                    code,
                    first_pair(f"{round_}-{attempt}", ada),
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


async def test_a_code_replayed_during_a_refresh_revokes_the_refresh_s_successor(
    postgres: Persistence,
) -> None:
    store = postgres.auth
    ada = await store.save_sign_in(sign_in("ada"), now=0)
    await store.save_client(client_id="client", registration="{}", now=0)
    await store.save_pending_sign_in(
        PendingSignIn(
            request_id="request",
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
    await store.complete_sign_in("request", code="code", subject=ada, code_expires_at=100, now=0)
    first = first_pair("family", ada)
    assert await store.exchange_authorization_code(
        "code", first, access_hash="a1", refresh_hash="r1", now=10
    )

    async with postgres.database.begin() as refresh:
        # Stands in for the refresh: it revokes the first pair and adds its successor.
        await refresh.execute(
            text("UPDATE mcp_auth_tokens SET revoked_at = 20 WHERE id = :id"), {"id": first.id}
        )
        refresh.add(
            TokenRow(
                **first.model_copy(update={"id": "successor"}).model_dump(),
                access_token_hash="a2",
                refresh_token_hash="r2",
            )
        )
        await refresh.flush()
        replay = asyncio.create_task(
            store.exchange_authorization_code(
                "code", first_pair("replay", ada), access_hash="a3", refresh_hash="r3", now=20
            )
        )
        await until_a_session_waits_on_a_lock(postgres)

    assert not await replay
    successor = await store.get_token_by_access_hash("a2")
    assert successor is not None
    assert successor.revoked_at == 20
