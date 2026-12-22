# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T10:07:08+00:00

from functools import partial

from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import RateLimitSettings
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings
from mcp_observability import configure_observability

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp import AuthMode
from swiss_registry_mcp.mcp import AuthSettings
from swiss_registry_mcp.mcp import create_auth
from swiss_registry_mcp.mcp import create_server
from swiss_registry_mcp.mcp import run_server
from swiss_registry_mcp.persistence import open_persistence
from swiss_registry_mcp.persistence import PersistenceSettings
from swiss_registry_mcp.persistence import sign_in_store
from swiss_registry_mcp.upstream import UpstreamSettings


def main() -> None:
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="swiss-registry-mcp",
        own_loggers=("swiss_registry_mcp",),
        logging=LoggingSettings(),
    )
    persistence_settings = PersistenceSettings()
    server_settings = ServerSettings()
    # Read only in zitadel mode, so a server without sign-in starts without its variables.
    zitadel = from_environment(ZitadelSettings) if AuthSettings().mode is AuthMode.ZITADEL else None
    sign_in = sign_in_store(persistence_settings.database) if zitadel is not None else None
    auth = create_auth(zitadel=zitadel, server=server_settings, store=sign_in)
    # The server lifespan closes the sign-in store's pool when it stops.
    persistence = partial(open_persistence, persistence_settings, sign_in)
    # Without sign-in there is no user to count tool calls under.
    rate_limit = RateLimitSettings() if auth is not None else None
    server = create_server(
        UpstreamSettings(),
        persistence,
        auth=auth,
        rate_limit=rate_limit,
        persons=contexts.PersonSettings(),
    )
    run_server(server, server_settings)


if __name__ == "__main__":
    main()
