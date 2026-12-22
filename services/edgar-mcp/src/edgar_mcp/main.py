# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import RateLimitSettings
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings
from mcp_observability import configure_observability
from pydantic import Field

from edgar_mcp.contexts import CompanyFactsSettings
from edgar_mcp.mcp import AuthMode
from edgar_mcp.mcp import AuthSettings
from edgar_mcp.mcp import create_auth
from edgar_mcp.mcp import create_server
from edgar_mcp.mcp import run_server
from edgar_mcp.mcp import ToolsSettings
from edgar_mcp.persistence import create_persistence
from edgar_mcp.persistence import PersistenceSettings
from edgar_mcp.upstream import UpstreamSettings


class _RateLimitSettings(RateLimitSettings):
    """Below every MCP's default: every user's calls spend the deployment's one SEC budget."""

    tool_calls_per_window: int = Field(default=30, ge=1)


def main() -> None:
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="edgar-mcp", own_loggers=("edgar_mcp",), logging=LoggingSettings()
    )
    server_settings = ServerSettings()
    persistence_settings = PersistenceSettings()
    # Read only in zitadel mode, so a server without sign-in starts without its variables.
    zitadel = from_environment(ZitadelSettings) if AuthSettings().mode is AuthMode.ZITADEL else None
    auth = create_auth(zitadel=zitadel, server=server_settings, store=persistence_settings.database)
    # Without sign-in there is no user to count tool calls under.
    rate_limit = _RateLimitSettings() if auth is not None else None
    server = create_server(
        from_environment(UpstreamSettings),
        create_persistence(persistence_settings),
        tools=ToolsSettings(),
        company_facts=CompanyFactsSettings(),
        auth=auth,
        rate_limit=rate_limit,
    )
    run_server(server, server_settings)


if __name__ == "__main__":
    main()
