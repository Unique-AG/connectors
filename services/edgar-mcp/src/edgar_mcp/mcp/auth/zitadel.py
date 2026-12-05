from fastmcp.server.auth.oidc_proxy import OIDCProxy
from mcp_auth.zitadel import create_zitadel_oidc_proxy
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings

from edgar_mcp.persistence import postgres_store
from edgar_mcp.persistence import StoreSettings


def create_auth(
    *, zitadel: ZitadelSettings | None, server: ServerSettings, store: StoreSettings | None
) -> OIDCProxy | None:
    """Signs users in with Zitadel. Without `zitadel`, as with `MCP_AUTH_MODE=none`, it is None.

    The sign-in state in Postgres is encrypted with a key derived from the signing key, so
    rotating it signs everyone out, as it would anyway.
    """
    if zitadel is None:
        return None
    assert store is not None, "Zitadel sign-in needs DATABASE_URL"
    return create_zitadel_oidc_proxy(
        zitadel=zitadel,
        base_url=server.base_url,
        client_storage=postgres_store(store),
        encryption_salt="edgar-mcp-sign-in",
        # Asks once per client and callback in a browser, not on every sign-in. Turning it off
        # would let any client registered with its own callback take a signed-in user's token.
        require_authorization_consent="remember",
    )
