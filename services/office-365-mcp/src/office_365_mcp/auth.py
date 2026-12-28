"""Microsoft Entra auth via FastMCP's AzureProvider with durable state.

Trap: the default state store is an encrypted file tree in the process's home directory. Every
token is a reference token re-validated on each request, so that store logs users out on every pod
restart and breaks outright at the second replica.

Under `organizations`, the stock provider expects an issuer no token carries and exchanges
On-Behalf-Of against `organizations`; `OrganizationsAzureProvider` binds both to the token's `tid`.
"""

import hashlib
import logging
from collections.abc import Mapping, Sequence
from typing import TypedDict, Unpack, final, override

import asyncpg
from azure.identity import AzureAuthorityHosts
from azure.identity.aio import OnBehalfOfCredential
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.azure import AzureProvider
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.utilities.auth import decode_jwt_payload
from key_value.aio.protocols import AsyncKeyValue
from key_value.aio.stores.postgresql import PostgreSQLStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
from mcp_configs import AsyncpgConnectArgs

from office_365_mcp.config import ORGANIZATIONS, DatabaseConfig, EntraConfig

logger = logging.getLogger(__name__)

# Trap: created by the store on first use, so the database user needs CREATE on schema. No
# migration: the columns are the store library's to define and keep in sync.
_OAUTH_TABLE_NAME = "oauth_kv"

# Trap: AzureProvider requires a non-OIDC scope. Entra omits OIDC scopes from the `scp` claim, so
# they cannot be enforced. Graph permissions are separate, redeemed per tool call by On-Behalf-Of.
_REQUIRED_SCOPES = ("access_as_user",)

_ENCRYPTION_SALT = "office-365-mcp-oauth-storage"

# Passed to the provider rather than left to its default, because the Entra module's registry is
# generated from this constant. A library default is a path the app registration carries, with no
# Python name for the registry to read.
_CALLBACK_PATH = "/auth/callback"

_NO_TENANT_RESTRICTION: frozenset[str] = frozenset()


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
        return await asyncpg.create_pool(  # pyright: ignore[reportUnknownMemberType]
            self._dsn, **self._connect_args
        )


def build_oauth_storage(entra: EntraConfig, database: DatabaseConfig) -> AsyncKeyValue:
    """Trap: FastMCP's default store encrypts. Handing it a bare table silently disables at-rest
    encryption while looking like valid configuration. The key material is the client secret via
    PBKDF2, so rotating that secret makes every existing row unreadable. A decryption error is then
    treated as a cache miss, and the user signs in again.
    """
    return FernetEncryptionWrapper(
        key_value=_OAuthStore(database.driver_dsn, database.connect_args),
        source_material=entra.client_secret.get_secret_value(),
        salt=_ENCRYPTION_SALT,
        raise_on_decryption_error=False,
    )


def home_tenant(claims: Mapping[str, object]) -> str | None:
    """Microsoft's rule for a multi-tenant app, as `AadIssuerValidator` implements it: substitute
    `tid` into the published issuer template and match exactly. Whether that tenant exists is
    Entra's call at the token endpoint, which refuses a non-GUID tenant with AADSTS399267.
    """
    tenant = claims.get("tid")
    if not isinstance(tenant, str) or not tenant:
        return None
    issuer = f"https://{AzureAuthorityHosts.AZURE_PUBLIC_CLOUD}/{tenant}/v2.0"
    return tenant if claims.get("iss") == issuer else None


class TenantBoundJWTVerifier(JWTVerifier):
    _allowed_tenant_ids: frozenset[str]

    def __init__(
        self, stock: JWTVerifier, allowed_tenant_ids: frozenset[str] = _NO_TENANT_RESTRICTION
    ) -> None:
        super().__init__(
            public_key=stock.public_key,
            jwks_uri=stock.jwks_uri,
            issuer=None,
            audience=stock.audience,
            algorithm=stock.algorithm,
            required_scopes=stock.required_scopes,
            base_url=stock.base_url,
            ssrf_safe=stock.ssrf_safe,
            http_client=stock._http_client,
        )
        self._allowed_tenant_ids = allowed_tenant_ids

    @override
    async def load_access_token(self, token: str) -> AccessToken | None:
        access_token = await super().load_access_token(token)
        if access_token is None:
            return None
        tenant = home_tenant(access_token.claims)
        if tenant is None:
            logger.warning(
                "Bearer token rejected for client %s: issuer %r is not tenant %r's",
                access_token.client_id,
                access_token.claims.get("iss"),
                access_token.claims.get("tid"),
            )
            return None
        if self._allowed_tenant_ids and tenant not in self._allowed_tenant_ids:
            logger.warning(
                "Bearer token rejected for client %s: tenant %r is not on the allowlist",
                access_token.client_id,
                tenant,
            )
            return None
        return access_token


class _Registration(TypedDict):
    client_id: str
    client_secret: str
    required_scopes: list[str]
    additional_authorize_scopes: list[str]
    redirect_path: str
    base_url: str
    client_storage: AsyncKeyValue
    enable_cimd: bool


@final
class OrganizationsAzureProvider(AzureProvider):
    def __init__(
        self,
        *,
        allowed_tenant_ids: frozenset[str] = _NO_TENANT_RESTRICTION,
        **registration: Unpack[_Registration],
    ) -> None:
        super().__init__(tenant_id=ORGANIZATIONS, **registration)
        assert self._base_authority == AzureAuthorityHosts.AZURE_PUBLIC_CLOUD, (
            "home_tenant() knows only the public cloud"
        )
        stock = self._token_validator
        assert isinstance(stock, JWTVerifier), (
            f"AzureProvider validates tokens with {type(stock).__name__}, not a JWTVerifier"
        )
        self._token_validator = TenantBoundJWTVerifier(stock, allowed_tenant_ids)

    @override
    async def get_obo_credential(self, user_assertion: str) -> OnBehalfOfCredential:
        """Copied: the parent binds the credential to `self._tenant_id`, `organizations` here."""
        key = hashlib.sha256(user_assertion.encode()).hexdigest()
        cached = self._obo_credentials.get(key)
        if cached is not None:
            self._obo_credentials.move_to_end(key)
            return cached

        tenant_id = home_tenant(decode_jwt_payload(user_assertion))
        assert tenant_id is not None, "the verifier accepted a token that binds no tenant"
        assert self._upstream_client_secret is not None, "_Registration.client_secret is required"
        credential = OnBehalfOfCredential(
            tenant_id=tenant_id,
            client_id=self._upstream_client_id,
            user_assertion=user_assertion,
            client_secret=self._upstream_client_secret.get_secret_value(),
            authority=f"https://{self._base_authority}",
        )
        self._obo_credentials[key] = credential
        while len(self._obo_credentials) > self._obo_max_credentials:
            _, evicted = self._obo_credentials.popitem(last=False)
            await evicted.close()
        return credential


def build_auth(
    entra: EntraConfig,
    base_url: str,
    client_storage: AsyncKeyValue,
    graph_scopes: Sequence[str],
) -> AzureProvider:
    registration = _Registration(
        client_id=entra.client_id,
        client_secret=entra.client_secret.get_secret_value(),
        required_scopes=list(_REQUIRED_SCOPES),
        additional_authorize_scopes=list(graph_scopes),
        redirect_path=_CALLBACK_PATH,
        base_url=base_url,
        client_storage=client_storage,
        enable_cimd=False,
    )
    if entra.multi_tenant:
        return OrganizationsAzureProvider(
            allowed_tenant_ids=entra.allowed_tenant_ids, **registration
        )
    return AzureProvider(tenant_id=entra.tenant_id, **registration)
