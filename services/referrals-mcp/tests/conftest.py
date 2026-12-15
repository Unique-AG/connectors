# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from collections.abc import AsyncIterator, Iterator
import io
import logging
from typing import cast

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.apps.config import UI_EXTENSION_ID
from mcp.client import advertise
from mcp_configs import ErrorDetailsPolicy
from mcp_configs import LogFormat
from mcp_configs import LoggingSettings
from mcp_configs import LogLevel
from mcp_configs import ServerSettings
from mcp_observability import configure_logging
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import AnyHttpUrl
import pytest

from referrals_mcp.contexts import ReportSettings
from referrals_mcp.upstream import UpstreamSettings
from tests.offline_server import build_server
from tests.offline_server import fake_report_settings
from tests.offline_server import fake_upstream_settings
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.offline_server import PollingClient


@pytest.fixture
def exporter() -> Iterator[InMemorySpanExporter]:
    """The spans of one test. The tracer provider is process-wide and settable only once, so
    the exporter attaches to whichever is in play, and is shut down to stop collecting.
    """
    attached = InMemorySpanExporter()
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    provider.add_span_processor(SimpleSpanProcessor(attached))
    yield attached
    attached.shutdown()


@pytest.fixture
def server_log() -> Iterator[io.StringIO]:
    """The lines the server writes as it does in production. The handler `configure_logging`
    adds to the root logger is pointed here, and every logger is put back as it was afterwards.
    """
    loggers = [
        logging.getLogger(),
        *(logging.getLogger(name) for name in logging.root.manager.loggerDict),
    ]
    kept = [
        (logger, logger.level, list(logger.handlers), list(logger.filters), logger.propagate)
        for logger in loggers
    ]
    record_factory = logging.getLogRecordFactory()
    before = list(logging.getLogger().handlers)
    configure_logging(
        LoggingSettings(
            log_level=LogLevel.INFO,
            error_details_policy=ErrorDetailsPolicy.REDACT,
            log_format=LogFormat.JSON,
            library_log_levels={},
            unsafe_library_log_levels={},
        ),
        own_loggers=("referrals_mcp",),
    )
    lines = io.StringIO()
    for handler in logging.getLogger().handlers:
        if handler not in before:
            _ = cast("logging.StreamHandler[io.StringIO]", handler).setStream(lines)
    yield lines
    logging.captureWarnings(False)
    logging.setLogRecordFactory(record_factory)
    for logger, level, handlers, filters, propagate in kept:
        logger.setLevel(level)
        logger.handlers = handlers
        logger.filters = filters
        logger.propagate = propagate


@pytest.fixture
def server_settings() -> ServerSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see."""
    return ServerSettings(
        host="127.0.0.1",
        port=8000,
        mcp_base_url=AnyHttpUrl("http://127.0.0.1:8000"),
        mcp_allowed_origins=[AnyHttpUrl("http://localhost:6274")],
    )


@pytest.fixture
def upstream_settings() -> UpstreamSettings:
    return fake_upstream_settings()


@pytest.fixture
def report_settings() -> ReportSettings:
    return fake_report_settings()


@pytest.fixture
def space() -> FakeSpace:
    """Stands in for Unique's space API."""
    return FakeSpace()


@pytest.fixture
def server(
    upstream_settings: UpstreamSettings, report_settings: ReportSettings, space: FakeSpace
) -> FastMCP:
    return build_server(upstream_settings, report_settings, space.transport())


@pytest.fixture
async def client(server: FastMCP) -> AsyncIterator[McpClient]:
    """A client that never negotiates the tasks extension, so it polls with a job id as every
    client did before tasks. One per test, so the reports it starts live for the whole test.
    """
    async with PollingClient(server) as connected:
        yield connected


@pytest.fixture
async def app_client(server: FastMCP) -> AsyncIterator[McpClient]:
    """A polling client that declares MCP Apps, as Claude does."""
    async with PollingClient(server, extensions=[advertise(UI_EXTENSION_ID)]) as connected:
        yield connected


@pytest.fixture
async def app_task_client(server: FastMCP) -> AsyncIterator[McpClient]:
    """A client that declares MCP Apps and opts in to background tasks."""
    async with Client(server, extensions=[advertise(UI_EXTENSION_ID)]) as connected:
        yield connected


@pytest.fixture
async def task_client(server: FastMCP) -> AsyncIterator[McpClient]:
    """A FastMCP client as it is by default, which opts in to background tasks."""
    async with Client(server) as connected:
        yield connected
