from functools import partial
import secrets

from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import RateLimitSettings
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings
from mcp_observability import configure_observability
from mcp_observability import SecretRedaction
from pydantic import SecretStr

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp import AuthMode
from unique_workspace_mcp.mcp import AuthSettings
from unique_workspace_mcp.mcp import create_auth
from unique_workspace_mcp.mcp import create_server
from unique_workspace_mcp.mcp import LocalUserSettings
from unique_workspace_mcp.mcp import run_server
from unique_workspace_mcp.persistence import open_persistence
from unique_workspace_mcp.persistence import PersistenceSettings
from unique_workspace_mcp.persistence import sign_in_store
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import UpstreamSettings


def main() -> None:
    server_settings = ServerSettings()
    upstream_settings = from_environment(UpstreamSettings)
    persistence_settings = PersistenceSettings()
    # Read only in zitadel mode, so a server without sign-in starts without its variables.
    zitadel = from_environment(ZitadelSettings) if AuthSettings().mode is AuthMode.ZITADEL else None
    transfers = (
        from_environment(contexts.TransferSettings)
        if zitadel is not None
        # One process on one machine: its links need not outlive it.
        else contexts.TransferSettings(link_secret=SecretStr(secrets.token_urlsafe(32)))
    )
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="unique-workspace-mcp",
        own_loggers=("unique_workspace_mcp",),
        logging=LoggingSettings(),
        redaction=SecretRedaction(
            secrets=_secrets(
                persistence_settings, upstream_settings, transfers=transfers, zitadel=zitadel
            )
        ),
    )
    auth = sign_in = rate_limit = local_user = None
    if zitadel is not None:
        sign_in = sign_in_store(persistence_settings.database)
        auth = create_auth(zitadel=zitadel, server=server_settings, store=sign_in)
        # Without sign-in there is no user to count tool calls under.
        rate_limit = RateLimitSettings()
    else:
        local = from_environment(LocalUserSettings)
        local_user = UniqueUser(company_id=local.company_id, user_id=local.user_id)
    server = create_server(
        upstream_settings,
        # The server lifespan closes the sign-in store's pool when it stops.
        partial(open_persistence, persistence_settings, sign_in),
        auth=auth,
        local_user=local_user,
        rate_limit=rate_limit,
        links=contexts.Links(transfers, base_url=server_settings.base_url),
        spaces=contexts.SpaceSettings(),
    )
    run_server(server, server_settings)


def _secrets(
    persistence: PersistenceSettings,
    upstream: UpstreamSettings,
    *,
    transfers: contexts.TransferSettings,
    zitadel: ZitadelSettings | None,
) -> tuple[str, ...]:
    """Every secret the deployment configures. Add each new one here."""
    keys = (
        upstream.api_key,
        transfers.link_secret,
        *((zitadel.jwt_signing_key, zitadel.client_secret) if zitadel else ()),
    )
    return (*(key.get_secret_value() for key in keys if key is not None), *persistence.passwords())


if __name__ == "__main__":
    main()
