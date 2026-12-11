# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T10:07:08+00:00

from key_value.aio.stores.memory import MemoryStore
from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import RateLimitSettings
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings
from mcp_observability import configure_observability

from swiss_registry_mcp.mcp import AuthMode
from swiss_registry_mcp.mcp import AuthSettings
from swiss_registry_mcp.mcp import create_auth
from swiss_registry_mcp.mcp import create_server
from swiss_registry_mcp.mcp import run_server
from swiss_registry_mcp.upstream import UpstreamSettings


def main() -> None:
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="swiss-registry-mcp",
        own_loggers=("swiss_registry_mcp",),
        logging=LoggingSettings(),
    )
    server_settings = ServerSettings()
    # Read only in zitadel mode, so a server without sign-in starts without its variables.
    zitadel = from_environment(ZitadelSettings) if AuthSettings().mode is AuthMode.ZITADEL else None
    # In memory, so every user signs in again after each restart. Fine for a demo; for a
    # deployment, add Postgres and keep the sign-ins there, as `--persistence postgres` does.
    auth = create_auth(zitadel=zitadel, server=server_settings, store=MemoryStore())
    # Without sign-in there is no user to count tool calls under.
    rate_limit = RateLimitSettings() if auth is not None else None
    server = create_server(
        UpstreamSettings(),
        auth=auth,
        rate_limit=rate_limit,
    )
    run_server(server, server_settings)


if __name__ == "__main__":
    main()
