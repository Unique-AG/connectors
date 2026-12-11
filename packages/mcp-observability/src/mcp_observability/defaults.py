"""What every MCP sets up, in one call and two middleware lists. Every piece is exported too, for an
MCP that needs another order."""

from collections.abc import Sequence
from importlib.metadata import version

from fastmcp.server.middleware import Middleware as McpMiddleware
from mcp_configs import ErrorDetailsPolicy
from mcp_configs import LoggingSettings
from mcp_configs import LogLevel
from mcp_configs import TracingSettings
from starlette.middleware import Middleware

from mcp_observability.correlation import RequestIdMiddleware
from mcp_observability.logging import configure_logging
from mcp_observability.ops import McpCallMetricsMiddleware
from mcp_observability.ops import http_metrics_middleware
from mcp_observability.redaction import RedactRequestSecretsMiddleware
from mcp_observability.redaction import RedactToolCallSecretsMiddleware
from mcp_observability.redaction import SecretRedaction
from mcp_observability.tool_calls import ToolCallObservabilityMiddleware
from mcp_observability.tracing import TraceContextMiddleware
from mcp_observability.tracing import configure_tracing


def configure_observability(
    *,
    service_name: str,
    own_loggers: Sequence[str],
    logging: LoggingSettings | None = None,
    tracing: TracingSettings | None = None,
    redaction: SecretRedaction | None = None,
    service_version: str | None = None,
) -> None:
    """Tracing, then logging, before anything logs. Settings not given are read from the
    environment, and the version from the installed `service_name` package."""
    logging = logging or LoggingSettings()
    configure_tracing(
        tracing or TracingSettings(),
        service_name=service_name,
        service_version=service_version or version(service_name),
        # A span has no level, so its error text goes out only when the log lines' would.
        error_details_policy=logging.error_details_policy
        if logging.log_level is LogLevel.DEBUG
        else ErrorDetailsPolicy.REDACT,
    )
    configure_logging(logging, own_loggers=own_loggers, redaction=redaction)


def observability_mcp_middleware() -> list[McpMiddleware]:
    """For `FastMCP(middleware=[*observability_mcp_middleware(), ...])`, outermost: the caller's
    access token redacted from every line, one line per tool call, and the call metrics."""
    return [
        RedactToolCallSecretsMiddleware(),
        ToolCallObservabilityMiddleware(),
        McpCallMetricsMiddleware(),
    ]


def observability_http_middleware() -> list[Middleware]:
    """For the HTTP app's `middleware=[*observability_http_middleware(), ...]`, outermost: the
    caller's trace continued, an id for every request, its bearer token redacted from every line,
    and the HTTP metrics. Serve the routes with `mount_ops_routes(mcp)`."""
    return [
        Middleware(TraceContextMiddleware),
        Middleware(RequestIdMiddleware),
        Middleware(RedactRequestSecretsMiddleware),
        http_metrics_middleware(),
    ]
