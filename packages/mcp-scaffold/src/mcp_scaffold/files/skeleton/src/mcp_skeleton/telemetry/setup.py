from mcp_configs import LoggingSettings
from mcp_observability import configure_observability

SERVICE_NAME = "mcp-skeleton"


def init_telemetry(settings: LoggingSettings) -> None:
    """Runs before anything logs. Tracing reads its settings (OTEL_*) from the environment.

    `mcp/` adds the rest: the middleware lists and the `/probe`, `/health` and `/metrics` routes.
    """
    configure_observability(
        service_name=SERVICE_NAME, own_loggers=("mcp_skeleton",), logging=settings
    )
