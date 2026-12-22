# mcp-scaffold-version: 0.0.1, timestamp: 2026-10-22T06:27:45+00:00

from functools import partial

from mcp_configs import ElicitationSettings
from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import RateLimitSettings
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings
from mcp_observability import configure_observability

from world_check_mcp.mcp import AuthMode
from world_check_mcp.mcp import AuthSettings
from world_check_mcp.mcp import create_auth
from world_check_mcp.mcp import create_server
from world_check_mcp.mcp import run_server
from world_check_mcp.persistence import open_persistence
from world_check_mcp.persistence import PersistenceSettings
from world_check_mcp.upstream import UpstreamSettings


def main() -> None:
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="world-check-mcp", own_loggers=("world_check_mcp",), logging=LoggingSettings()
    )
    server_settings = ServerSettings()
    persistence_settings = PersistenceSettings()
    # Read only in zitadel mode, so a server without sign-in starts without its variables.
    zitadel = from_environment(ZitadelSettings) if AuthSettings().mode is AuthMode.ZITADEL else None
    auth = create_auth(zitadel=zitadel, server=server_settings, store=persistence_settings.store)
    persistence = partial(open_persistence, persistence_settings)
    # Without sign-in there is no user to count tool calls under.
    rate_limit = RateLimitSettings() if auth is not None else None
    server = create_server(
        from_environment(UpstreamSettings),
        persistence,
        elicitation=ElicitationSettings(),
        auth=auth,
        rate_limit=rate_limit,
    )
    run_server(server, server_settings)


if __name__ == "__main__":
    main()
