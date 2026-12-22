# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

from functools import partial

from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import RateLimitSettings
from mcp_configs import ServerSettings

from morningstar_mcp.mcp import AuthSettings
from morningstar_mcp.mcp import create_server
from morningstar_mcp.mcp import run_server
from morningstar_mcp.mcp import SessionSettings
from morningstar_mcp.persistence import open_persistence
from morningstar_mcp.persistence import PersistenceSettings
from morningstar_mcp.telemetry import init_telemetry
from morningstar_mcp.upstream import UpstreamSettings


def main() -> None:
    init_telemetry(LoggingSettings())
    persistence = partial(open_persistence, PersistenceSettings())
    server_settings = ServerSettings()
    server = create_server(
        from_environment(UpstreamSettings),
        persistence,
        auth=AuthSettings(),
        rate_limit=RateLimitSettings(),
        base_url=server_settings.base_url,
    )
    run_server(server, server_settings, stateful=SessionSettings().stateful_http)


if __name__ == "__main__":
    main()
