from fastmcp.server.auth.oidc_proxy import OIDCProxy
from key_value.aio.protocols import AsyncKeyValue
from mcp_auth.zitadel import create_zitadel_oidc_proxy
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings


def create_auth(
    *, zitadel: ZitadelSettings, server: ServerSettings, store: AsyncKeyValue
) -> OIDCProxy:
    """Signs users in with Zitadel, keeping the sign-ins in `store`, encrypted with a key derived
    from ZITADEL_JWT_SIGNING_KEY. Changing the salt or that key signs every user out.

    `mcp_auth.zitadel.create_zitadel_oidc_proxy` also takes the scopes clients may ask for and
    whether the consent page is shown once per client.
    """
    return create_zitadel_oidc_proxy(
        zitadel=zitadel,
        base_url=server.base_url,
        client_storage=store,
        encryption_salt="mcp-skeleton-sign-in",
    )
