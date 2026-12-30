import logging
from collections.abc import Sequence
from typing import Literal
from typing import override

from fastmcp.server.auth import AccessToken
from fastmcp.server.auth import TokenVerifier
from fastmcp.server.auth.oauth_proxy.upstream import OAuthError
from fastmcp.server.auth.oidc_proxy import DEFAULT_OIDC_DISCOVERY_TIMEOUT_SECONDS
from fastmcp.server.auth.oidc_proxy import OIDCConfiguration
from fastmcp.server.auth.oidc_proxy import OIDCProxy
from fastmcp.server.auth.providers.jwt import JWTVerifier
from key_value.aio.protocols import AsyncKeyValue
from key_value.aio.stores.memory import MemoryStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
from mcp.server.auth.provider import RefreshToken
from mcp.server.auth.provider import TokenError
from mcp.shared.auth import OAuthClientInformationFull
from mcp.shared.auth import OAuthToken
from mcp_configs import ZitadelSettings
from pydantic import AnyHttpUrl

# 10,000 registrations take ~13.4 MiB encrypted, keeping a 256 Mi pod well under its memory limit.
DEFAULT_MAX_STORE_ENTRIES = 10_000
DEFAULT_CLIENT_REGISTRATION_TTL_SECONDS = 7 * 24 * 60 * 60

# Always asked for and required: the org check and the tenant claim read `resourceowner`.
_IDENTITY_SCOPES = (
    "openid",
    "profile",
    "urn:zitadel:iam:user:resourceowner",
)
# Asked for and registrable, never required: Zitadel omits custom scopes such as `mcp:*` from the
# token, so requiring them would refuse every sign-in.
_DEFAULT_SCOPES = (
    "mcp:tools",
    "mcp:prompts",
    "mcp:resources",
    "mcp:resource-templates",
    "email",
    "offline_access",
)
# Asked for when an org id is set, never registered. Zitadel rejects a client that registers it.
_ORG_SCOPE_PREFIX = "urn:zitadel:iam:org:id:"
_ORG_CLAIM = "urn:zitadel:iam:user:resourceowner:id"
_logger = logging.getLogger(__name__)


class IdTokenVerifier(TokenVerifier):
    """`verifier` plus, with `org_id`, a check that the user is in that org: no claim, no access.
    `required_scopes` is what FastMCP checks on its own tokens, never on the id token."""

    _verifier: TokenVerifier
    _org_id: str | None

    def __init__(
        self, verifier: TokenVerifier, *, org_id: str | None, required_scopes: list[str]
    ) -> None:
        super().__init__(required_scopes=required_scopes)
        self._verifier = verifier
        self._org_id = org_id

    @override
    async def verify_token(self, token: str) -> AccessToken | None:
        verified = await self._verifier.verify_token(token)
        if verified is None:
            return None
        if self._org_id is not None:
            org = verified.claims.get(_ORG_CLAIM)
            if org != self._org_id:
                _logger.warning(
                    "Sign-in refused: %s",
                    "token has no org claim" if org is None else "token is for a different org",
                )
                return None
        return verified


class ZitadelOIDCProxy(OIDCProxy):
    @override
    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        try:
            return await super().exchange_refresh_token(client, refresh_token, scopes)
        except OAuthError as error:
            raise TokenError(
                "invalid_grant", f"Upstream refused the refresh: {error.error}"
            ) from error


def create_zitadel_oidc_proxy(
    *,
    zitadel: ZitadelSettings,
    base_url: str,
    client_storage: AsyncKeyValue | None = None,
    encryption_salt: str | None,
    require_authorization_consent: bool | Literal["remember"] = True,
    scopes: Sequence[str] | None = None,
    extra_scopes: Sequence[str] = (),
    max_store_entries: int = DEFAULT_MAX_STORE_ENTRIES,
    client_registration_ttl_seconds: int | None = DEFAULT_CLIENT_REGISTRATION_TTL_SECONDS,
) -> OIDCProxy:
    """Signs users in with Zitadel from `ZitadelSettings`. The scopes, `encryption_salt` and consent
    are described in packages/mcp-architecture/guides/auth.md."""
    secret = _client_secret(zitadel)
    assert client_storage is not None or max_store_entries > 0, "max_store_entries must be positive"
    storage = (
        MemoryStore(max_entries_per_collection=max_store_entries)
        if client_storage is None
        else client_storage
    )
    store = storage
    assert encryption_salt != "", "encryption_salt is empty; pass None to leave the store as is"
    if encryption_salt is not None:
        store = FernetEncryptionWrapper(
            key_value=storage,
            source_material=zitadel.jwt_signing_key.get_secret_value(),
            salt=encryption_salt,
            raise_on_decryption_error=False,
        )
    registrable = _registrable_scopes(_DEFAULT_SCOPES if scopes is None else scopes, extra_scopes)
    org_scope = [f"{_ORG_SCOPE_PREFIX}{zitadel.org_id}"] if zitadel.org_id else []
    return ZitadelOIDCProxy(
        config_url=zitadel.config_url,
        client_id=zitadel.client_id,
        client_secret=secret,
        base_url=base_url,
        token_endpoint_auth_method="none" if secret is None else "client_secret_post",
        client_storage=store,
        jwt_signing_key=zitadel.jwt_signing_key.get_secret_value(),
        verify_id_token=True,
        token_verifier=_id_token_verifier(zitadel),
        valid_scopes=registrable,
        extra_authorize_params={"scope": " ".join([*registrable, *org_scope])},
        require_authorization_consent=require_authorization_consent,
        client_registration_ttl_seconds=client_registration_ttl_seconds,
        enable_cimd=False,
    )


def _registrable_scopes(scopes: Sequence[str], extra_scopes: Sequence[str]) -> list[str]:
    chosen = [*scopes, *extra_scopes]
    for scope in chosen:
        assert not scope.startswith(_ORG_SCOPE_PREFIX), (
            f"{scope} is an org scope, which Zitadel refuses to register. Set ZITADEL_ORG_ID."
        )
    return list(dict.fromkeys([*_IDENTITY_SCOPES, *chosen]))


def _client_secret(zitadel: ZitadelSettings) -> str | None:
    secret = zitadel.client_secret
    if secret is None:
        return None
    return secret.get_secret_value() or None


def _id_token_verifier(zitadel: ZitadelSettings) -> IdTokenVerifier:
    oidc = OIDCConfiguration.get_oidc_configuration(
        AnyHttpUrl(zitadel.config_url),
        strict=None,
        timeout_seconds=DEFAULT_OIDC_DISCOVERY_TIMEOUT_SECONDS,
    )
    return IdTokenVerifier(
        JWTVerifier(
            jwks_uri=str(oidc.jwks_uri),
            issuer=str(oidc.issuer),
            audience=zitadel.client_id,
        ),
        org_id=zitadel.org_id,
        required_scopes=list(_IDENTITY_SCOPES),
    )


__all__ = [
    "DEFAULT_CLIENT_REGISTRATION_TTL_SECONDS",
    "DEFAULT_MAX_STORE_ENTRIES",
    "IdTokenVerifier",
    "create_zitadel_oidc_proxy",
]
