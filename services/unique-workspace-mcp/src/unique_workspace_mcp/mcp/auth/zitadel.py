# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

from fastmcp.server.auth.oidc_proxy import OIDCProxy
from key_value.aio.protocols import AsyncKeyValue
from mcp_auth.zitadel import create_zitadel_oidc_proxy
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings


def create_auth(
    *, zitadel: ZitadelSettings | None, server: ServerSettings, store: AsyncKeyValue | None
) -> OIDCProxy | None:
    """Signs users in with Zitadel, keeping the sign-ins encrypted in `store`; None without Zitadel.
    Changing the salt or ZITADEL_JWT_SIGNING_KEY signs every user out.
    """
    if zitadel is None:
        return None
    assert store is not None, "Zitadel sign-in needs a store for its sign-ins"
    return create_zitadel_oidc_proxy(
        zitadel=zitadel,
        base_url=server.base_url,
        client_storage=store,
        encryption_salt="unique-workspace-mcp-sign-in",
    )
