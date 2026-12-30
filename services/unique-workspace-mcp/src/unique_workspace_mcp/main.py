from functools import partial

from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import RateLimitSettings
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings
from mcp_observability import configure_observability
from mcp_observability import SecretRedaction

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp import create_auth
from unique_workspace_mcp.mcp import create_server
from unique_workspace_mcp.mcp import run_server
from unique_workspace_mcp.persistence import open_persistence
from unique_workspace_mcp.persistence import PersistenceSettings
from unique_workspace_mcp.persistence import sign_in_store
from unique_workspace_mcp.upstream import UpstreamSettings


def main() -> None:
    server_settings = ServerSettings()
    upstream_settings = from_environment(UpstreamSettings)
    persistence_settings = PersistenceSettings()
    zitadel = from_environment(ZitadelSettings)
    transfers = from_environment(contexts.TransferSettings)
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="unique-workspace-mcp",
        own_loggers=("unique_workspace_mcp",),
        logging=LoggingSettings(),
        redaction=SecretRedaction(
            secrets=_secrets(persistence_settings, transfers=transfers, zitadel=zitadel)
        ),
    )
    sign_in = sign_in_store(persistence_settings.database)
    server = create_server(
        upstream_settings,
        # The server lifespan closes the sign-in store's pool when it stops.
        partial(open_persistence, persistence_settings, sign_in),
        auth=create_auth(zitadel=zitadel, server=server_settings, store=sign_in),
        rate_limit=RateLimitSettings(),
        links=partial(contexts.Links, transfers, base_url=server_settings.base_url),
        spaces=contexts.SpaceSettings(),
    )
    run_server(server, server_settings)


def _secrets(
    persistence: PersistenceSettings,
    *,
    transfers: contexts.TransferSettings,
    zitadel: ZitadelSettings,
) -> tuple[str, ...]:
    """Every secret the deployment configures. Add each new one here."""
    keys = (transfers.link_secret, zitadel.jwt_signing_key, zitadel.client_secret)
    return (*(key.get_secret_value() for key in keys if key is not None), *persistence.passwords())


if __name__ == "__main__":
    main()
