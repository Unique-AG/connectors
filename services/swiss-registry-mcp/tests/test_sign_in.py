import asyncio
from collections.abc import Mapping
from datetime import datetime
from datetime import timedelta
from datetime import UTC
import ssl
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import asyncpg
from key_value.aio.errors import StoreSetupError
from pydantic import SecretStr
import pytest
from sqlalchemy import select

from swiss_registry_mcp.persistence import DatabaseSettings
from swiss_registry_mcp.persistence import open_persistence
from swiss_registry_mcp.persistence import PersistenceSettings
from swiss_registry_mcp.persistence.persistence import cull_expired_sign_ins
from swiss_registry_mcp.persistence.sign_in import KeyValueRow
from swiss_registry_mcp.persistence.sign_in import sign_in_store
from tests.offline_server import open_fake_persistence


def _pool(*, fetchval: AsyncMock, close: AsyncMock) -> MagicMock:
    pool = MagicMock(spec=asyncpg.Pool)
    pool.fetchval = fetchval
    pool.close = close
    return pool


async def test_the_sign_in_store_makes_a_new_pool_after_a_failed_setup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "postgresql://user:secret@localhost:5432/swiss_registry_mcp"
    store = sign_in_store(DatabaseSettings(url=SecretStr(url)))
    broken_close = AsyncMock()
    healthy_fetchval = AsyncMock(return_value=True)
    pools = [
        _pool(
            fetchval=AsyncMock(side_effect=ConnectionError("database restarting")),
            close=broken_close,
        ),
        _pool(fetchval=healthy_fetchval, close=AsyncMock()),
    ]
    create_pool = AsyncMock(side_effect=pools)
    monkeypatch.setattr("swiss_registry_mcp.persistence.sign_in.asyncpg.create_pool", create_pool)

    with pytest.raises(StoreSetupError):
        await store.setup()
    await store.setup()

    assert create_pool.await_count == 2
    broken_close.assert_awaited_once()
    healthy_fetchval.assert_awaited_once()


async def test_the_sign_in_pool_connects_as_the_settings_say(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "postgresql://user:secret@db.example.com:5432/app?prepared_statement_cache_size=0"
    settings = DatabaseSettings(url=SecretStr(url), ssl_mode="verify", pool_size=3)
    store = sign_in_store(settings)
    pool = _pool(fetchval=AsyncMock(return_value=True), close=AsyncMock())
    create_pool = AsyncMock(return_value=pool)
    monkeypatch.setattr("swiss_registry_mcp.persistence.sign_in.asyncpg.create_pool", create_pool)

    await store.setup()

    call = create_pool.await_args
    assert call is not None
    dsn: str = call.args[0]  # pyright: ignore[reportAny]
    options: Mapping[str, object] = call.kwargs
    context = options["ssl"]
    assert "prepared_statement_cache_size" not in dsn
    assert (options["min_size"], options["max_size"], options["statement_cache_size"]) == (1, 3, 0)
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode is ssl.CERT_REQUIRED


async def test_the_cull_deletes_the_expired_sign_ins_only() -> None:
    now = datetime.now(UTC)
    rows = {
        "expired": now - timedelta(hours=1),
        "live": now + timedelta(hours=1),
        "forever": None,
    }
    async with open_fake_persistence() as persistence:
        async with persistence.database.begin() as session:
            session.add_all(
                KeyValueRow(collection="c", key=key, value={}, expires_at=expires_at)
                for key, expires_at in rows.items()
            )

        await cull_expired_sign_ins(persistence.database)

        async with persistence.database() as session:
            kept = set(await session.scalars(select(KeyValueRow.key)))
    assert kept == {"live", "forever"}


async def test_the_cull_stops_with_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def cull(*_args: object, **_kwargs: object) -> None:
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr("swiss_registry_mcp.persistence.persistence._cull_periodically", cull)
    url = "postgresql://user:secret@localhost:5432/swiss_registry_mcp"
    settings = PersistenceSettings(database=DatabaseSettings(url=SecretStr(url)))

    async with open_persistence(settings, sign_in_store(settings.database)):
        await started.wait()
    await asyncio.sleep(0)

    assert cancelled.is_set()


async def test_a_concurrent_first_call_waits_for_a_failed_setup_to_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "postgresql://user:secret@localhost:5432/swiss_registry_mcp"
    store = sign_in_store(DatabaseSettings(url=SecretStr(url)))
    closing, finish_closing = asyncio.Event(), asyncio.Event()

    async def slow_close() -> None:
        closing.set()
        await finish_closing.wait()

    healthy_close = AsyncMock()
    pools = [
        _pool(
            fetchval=AsyncMock(side_effect=ConnectionError("database restarting")),
            close=AsyncMock(side_effect=slow_close),
        ),
        _pool(fetchval=AsyncMock(return_value=True), close=healthy_close),
    ]
    monkeypatch.setattr(
        "swiss_registry_mcp.persistence.sign_in.asyncpg.create_pool",
        AsyncMock(side_effect=pools),
    )

    first = asyncio.create_task(store.setup())
    await closing.wait()
    second = asyncio.create_task(store.setup())
    await asyncio.sleep(0)
    finish_closing.set()
    with pytest.raises(StoreSetupError):
        await first
    await second

    healthy_close.assert_not_awaited()
