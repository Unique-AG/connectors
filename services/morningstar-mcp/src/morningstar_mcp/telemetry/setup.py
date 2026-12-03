# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

from importlib.metadata import version
import logging
from typing import override

from fastmcp import FastMCP
from mcp_configs import LoggingSettings
from mcp_configs import TracingSettings
from mcp_observability import configure_logging
from mcp_observability import configure_tracing
from mcp_observability import setup_ops
from starlette.middleware import Middleware

SERVICE_NAME = "morningstar-mcp"


def init_telemetry(settings: LoggingSettings) -> None:
    """Runs before anything logs. Tracing reads its settings (OTEL_*) from the environment."""
    configure_tracing(
        TracingSettings(),
        service_name=SERVICE_NAME,
        service_version=version(SERVICE_NAME),
        error_details_policy=settings.error_details_policy,
    )
    configure_logging(settings, own_loggers=("morningstar_mcp",))
    for name, kind in _FILTERS.items():
        logger = logging.getLogger(name)
        if not any(isinstance(kept, kind) for kept in logger.filters):
            logger.addFilter(kind())


def instrument(mcp: FastMCP) -> Middleware:
    """Mounts /probe, /health and /metrics, and returns the app's HTTP metrics middleware.

    Every tool, resource and prompt call is counted, timed and logged as well.
    """
    return setup_ops(mcp)


class _OnlyExceptions(logging.Filter):
    """Keeps only the MCP client's lines that report an exception, whatever LIBRARY_LOG_LEVELS
    says: their text is fixed, and the shared logging redacts the exception's. Every other line
    quotes what Morningstar sent, such as a content type or an event name, or at DEBUG the tool
    arguments and results of every call proxied to it.
    """

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno > logging.DEBUG and record.exc_info is not None


class _NoDebug(logging.Filter):
    """Drops a library's DEBUG lines, whatever LIBRARY_LOG_LEVELS says: SQLAlchemy's print the
    rows a query returns, such as authorization codes, which `hide_parameters` does not hide,
    and FastMCP's print the URI of each resource a caller reads.
    """

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno > logging.DEBUG


class _NoResourceUri(logging.Filter):
    """Drops the URI from FastMCP's line for a resource read that failed: it is what the caller
    asked for. The exception stays, which the shared logging redacts.
    """

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str) and record.msg.startswith(_FAILED_READ):
            record.msg = _FAILED_READ.strip()
            record.args = ()
        return True


_FAILED_READ = "Error reading resource "
# A filter applies to the lines its own logger makes, not those of a child.
_FILTERS: dict[str, type[logging.Filter]] = {
    "mcp.client.streamable_http": _OnlyExceptions,
    "sqlalchemy.engine.Engine": _NoDebug,
    "fastmcp.client.mixins.resources": _NoDebug,
    "fastmcp.server.mixins.mcp_operations": _NoDebug,
    "fastmcp.server.server": _NoResourceUri,
}
