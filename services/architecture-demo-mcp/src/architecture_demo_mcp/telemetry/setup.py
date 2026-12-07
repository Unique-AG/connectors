# mcp-scaffold-commit: 9a91a8864afe, timestamp: 2026-10-21T12:09:32+00:00

from mcp_configs import LoggingSettings
from mcp_observability import configure_observability
from mcp_observability import SecretRedaction

SERVICE_NAME = "architecture-demo-mcp"


def init_telemetry(settings: LoggingSettings, *, secrets: tuple[str, ...]) -> None:
    """Runs before anything logs. Tracing reads its settings (OTEL_*) from the environment.

    Every log line has `secrets`, the ones the deployment configures, replaced with `[Redacted]`.
    `mcp/` adds the rest: the middleware lists and the `/probe`, `/health` and `/metrics` routes.
    """
    configure_observability(
        service_name=SERVICE_NAME,
        own_loggers=("architecture_demo_mcp",),
        logging=settings,
        redaction=SecretRedaction(secrets=secrets),
    )
