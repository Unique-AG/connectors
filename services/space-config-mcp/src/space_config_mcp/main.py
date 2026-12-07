import logging

from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import ServerSettings
from mcp_observability import configure_observability
from pydantic import ValidationError

from space_config_mcp.mcp import AuthSettings
from space_config_mcp.mcp import create_server
from space_config_mcp.mcp import run_server
from space_config_mcp.persistence import PersistenceSettings
from space_config_mcp.upstream import UpstreamSettings

_LOG = logging.getLogger(__name__)
# What sign-in needs. With none of them set, the server starts without auth, on loopback only.
_AUTH_VARIABLES = frozenset(
    {
        "UNIQUE_MCP_PUBLIC_BASE_URL",
        "ZITADEL_BASE_URL",
        "ZITADEL_CLIENT_ID",
        "ZITADEL_JWT_SIGNING_KEY",
    }
)


def main() -> None:
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="space-config-mcp",
        own_loggers=("space_config_mcp",),
        logging=LoggingSettings(),
    )
    server = create_server(
        from_environment(UpstreamSettings),
        from_environment(PersistenceSettings),
        _auth_settings(),
    )
    run_server(server, ServerSettings())


def _auth_settings() -> AuthSettings | None:
    """None when no sign-in variable is set. Any other problem stops the server: pydantic's error
    names the variable and, as `shared_config` hides input, never shows its value.
    """
    try:
        return from_environment(AuthSettings)
    except ValidationError as error:
        problems = error.errors()
        missing = frozenset(
            str(problem["loc"][0]) for problem in problems if problem["type"] == "missing"
        )
        if missing != _AUTH_VARIABLES or len(problems) != len(missing):
            raise
        _LOG.warning(
            "ZITADEL_* / UNIQUE_MCP_PUBLIC_BASE_URL not set — "
            "starting without auth (local dev only, never use in production)"
        )
        return None


if __name__ == "__main__":
    main()
