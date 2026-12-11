from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import asyncpg
from key_value.aio.errors import StoreSetupError
from pydantic import SecretStr
import pytest

from swiss_registry_mcp.persistence import DatabaseSettings
from swiss_registry_mcp.persistence.sign_in import sign_in_store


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
