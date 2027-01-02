"""Durable OAuth proxy storage — see auth/__init__.py:build_auth.

Every FastMCP-issued access token is a reference token, re-validated against
this store on every request, so losing it on a pod restart or across replicas
logs out every user. Settings._storage_must_be_durable already refuses to
boot without a durable config or an explicit ephemeral opt-in, so exactly one
of the two branches below is valid by the time this runs.
"""

import base64
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import override

import asyncpg
from cryptography.fernet import Fernet
from key_value.aio.protocols import AsyncKeyValue
from key_value.aio.stores.filetree import FileTreeStore
from key_value.aio.stores.postgresql import PostgreSQLStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
from mcp_configs import AsyncpgConnectArgs

from kb_mcp.settings import Settings

_OAUTH_TABLE_NAME = "oauth_kv"


def _fernet_key_from_hex(hex_key: str) -> bytes:
    """ENCRYPTION_KEY is raw hex (openssl rand -hex 32); Fernet needs those
    same 32 bytes urlsafe-base64-encoded.
    """
    return base64.urlsafe_b64encode(bytes.fromhex(hex_key))


class _OAuthStore(PostgreSQLStore):
    """A `PostgreSQLStore` that also passes `connect_args`, which carry the Entra login."""

    _dsn: str
    _connect_args: AsyncpgConnectArgs

    def __init__(self, dsn: str, connect_args: AsyncpgConnectArgs) -> None:
        super().__init__(url=dsn, table_name=_OAUTH_TABLE_NAME, auto_create=True)
        self._dsn = dsn
        self._connect_args = connect_args

    @override
    async def _create_pool(self) -> asyncpg.Pool:
        return await asyncpg.create_pool(self._dsn, **self._connect_args)


# Cached so the questions a tool asks share this pool.
@lru_cache(maxsize=1)
def build_storage(settings: Settings) -> AsyncKeyValue:
    """Durable, encrypted OAuth state. Fails closed — never silently ephemeral."""
    if settings.database_dsn and settings.encryption_key:
        store = _OAuthStore(settings.database_dsn, settings.database_connect_args)
        # Decryption failure = cache miss, so key rotation costs one re-login.
        return FernetEncryptionWrapper(
            key_value=store,
            fernet=Fernet(
                _fernet_key_from_hex(settings.encryption_key.get_secret_value())
            ),
            raise_on_decryption_error=False,
        )

    # Only reachable because the settings validator allowed it (dev opt-in).
    assert settings.allow_ephemeral_oauth_storage

    dev_dir = Path(tempfile.gettempdir()) / "kb-mcp-oauth-dev"
    return FernetEncryptionWrapper(
        key_value=FileTreeStore(data_directory=dev_dir),
        source_material="kb-mcp-local-dev-oauth-storage",
        salt="kb-mcp-local-dev",
        raise_on_decryption_error=False,
    )
