import asyncio
import io
import json
import logging
from collections.abc import AsyncIterator
from collections.abc import Iterator
from typing import cast

import httpx
import mcp_types as mt
import pytest
from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.transports import FastMCPTransport
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools import ToolResult
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp_configs import ErrorDetailsPolicy
from mcp_configs import LoggingSettings
from mcp_configs import LogLevel
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from starlette.middleware import Middleware

from mcp_observability import McpCallMetricsMiddleware
from mcp_observability import PinoJsonFormatter
from mcp_observability import RedactToolCallSecretsMiddleware
from mcp_observability import ToolCallObservabilityMiddleware
from mcp_observability import configure_logging
from mcp_observability import http_metrics_middleware
from mcp_observability import metrics_text
from mcp_observability import mount_ops_routes
from mcp_observability import trace_arguments

_CANARY = "zq-canary-value"


def instrument(server: FastMCP) -> Middleware:
    """The routes, the call metrics innermost, and the HTTP metrics middleware for the app."""
    mount_ops_routes(server)
    server.add_middleware(McpCallMetricsMiddleware())
    return http_metrics_middleware()


@pytest.fixture
def settings() -> LoggingSettings:
    return LoggingSettings()


@pytest.fixture
def pino(settings: LoggingSettings) -> Iterator[io.StringIO]:
    """What the output handler writes, read back line by line."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    own_level = logging.getLogger("mcp_observability").level
    root.handlers = []
    configure_logging(settings, own_loggers=("tests",))
    written = io.StringIO()
    (output,) = [
        cast("logging.StreamHandler[io.TextIOBase]", handler)
        for handler in root.handlers
        if isinstance(handler.formatter, PinoJsonFormatter)
    ]
    output.setStream(written)
    yield written
    root.handlers, root.level = handlers, level
    logging.getLogger("mcp_observability").setLevel(own_level)


class _RefusedError(ToolError):
    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code: int = status_code


@pytest.fixture
async def client() -> AsyncIterator[Client[FastMCPTransport]]:
    server = FastMCP("kiosk", middleware=[ToolCallObservabilityMiddleware()])
    instrument(server)

    @server.tool
    @trace_arguments("till", result=lambda sold: {"sold": sold})
    async def sell(till: int, note: str) -> int:
        del note
        return till * 2

    @server.tool
    async def missing() -> str:
        raise ToolError(f"No till named {_CANARY}")

    @server.tool
    async def crash() -> str:
        raise KeyError(_CANARY)

    @server.tool
    async def refused() -> str:
        raise _RefusedError(f"Till {_CANARY} is locked", status_code=403)

    @server.tool
    async def throttled() -> str:
        request = httpx.Request("GET", f"https://till.example/{_CANARY}")
        response = httpx.Response(429, request=request)
        raise httpx.HTTPStatusError(
            f"Too many requests for {_CANARY}", request=request, response=response
        )

    async with Client(server) as connected:
        yield connected


def _any_lines(pino: io.StringIO) -> list[dict[str, object]]:
    return [cast("dict[str, object]", json.loads(line)) for line in pino.getvalue().splitlines()]


def _lines(pino: io.StringIO) -> list[dict[str, object]]:
    lines = _any_lines(pino)
    assert _CANARY not in json.dumps(lines)
    return lines


def _tool_lines(pino: io.StringIO) -> list[dict[str, object]]:
    return [line for line in _lines(pino) if str(line["msg"]).startswith("Tool call")]


async def test_a_call_logs_started_and_completed_with_the_declared_values_only(
    client: Client[FastMCPTransport], pino: io.StringIO
) -> None:
    await client.call_tool("sell", {"till": 3, "note": _CANARY})

    started, completed = _tool_lines(pino)
    assert started["msg"] == "Tool call started"
    assert started["tool"] == "sell"
    assert started["argument_names"] == ["note", "till"]
    assert completed["msg"] == "Tool call completed"
    assert completed["log_level"] == "info"
    assert completed["till"] == 3
    assert completed["sold"] == 6
    assert isinstance(completed["duration_ms"], float)


async def test_a_tool_error_is_a_warning_naming_the_error_without_its_text(
    client: Client[FastMCPTransport], pino: io.StringIO
) -> None:
    await client.call_tool("missing", {}, raise_on_error=False)

    _, failed = _tool_lines(pino)
    assert failed["msg"] == "Tool call failed"
    assert failed["log_level"] == "warn"
    assert failed["error_type"] == "ToolError"
    assert "err" not in failed


async def test_a_bug_is_an_error_with_frames_and_types_but_no_message(
    client: Client[FastMCPTransport], pino: io.StringIO
) -> None:
    await client.call_tool("crash", {}, raise_on_error=False)

    _, failed = _tool_lines(pino)
    assert failed["log_level"] == "error"
    err = cast("dict[str, str]", failed["err"])
    assert "KeyError" in err["stack"]
    assert "message" not in err


@pytest.mark.parametrize(("tool", "status_code"), [("refused", 403), ("throttled", 429)])
async def test_a_failure_names_the_status_code_it_or_its_cause_carries(
    client: Client[FastMCPTransport], pino: io.StringIO, tool: str, status_code: int
) -> None:
    await client.call_tool(tool, {}, raise_on_error=False)

    _, failed = _tool_lines(pino)
    assert failed["status_code"] == status_code
    assert "err" not in failed or "message" not in cast("dict[str, str]", failed["err"])


@pytest.mark.parametrize(
    "settings",
    [LoggingSettings(log_level=LogLevel.DEBUG, error_details_policy=ErrorDetailsPolicy.DISCLOSE)],
)
async def test_the_error_text_goes_only_on_a_debug_line_when_disclosed(
    client: Client[FastMCPTransport], pino: io.StringIO
) -> None:
    await client.call_tool("crash", {}, raise_on_error=False)

    lines = _any_lines(pino)
    _, failed, details = [line for line in lines if str(line["msg"]).startswith("Tool call")]
    assert failed["log_level"] == "error"
    assert failed["error_type"] == "ToolError"
    assert _CANARY not in json.dumps(failed)
    assert details["msg"] == "Tool call error details"
    assert details["log_level"] == "debug"
    assert details["tool"] == "crash"
    assert _CANARY in cast("dict[str, str]", details["err"])["message"]
    assert not [
        line for line in lines if line["log_level"] != "debug" and _CANARY in json.dumps(line)
    ]


@pytest.mark.parametrize("settings", [LoggingSettings(log_level=LogLevel.DEBUG)])
async def test_the_error_text_stays_out_of_the_debug_line_unless_disclosed(
    client: Client[FastMCPTransport], pino: io.StringIO
) -> None:
    await client.call_tool("crash", {}, raise_on_error=False)

    lines = _any_lines(pino)
    (details,) = [line for line in lines if line["msg"] == "Tool call error details"]
    assert details["error_type"] == "ToolError"
    assert "err" not in details
    assert _CANARY not in json.dumps(details)


async def test_an_invalid_argument_is_named_but_not_quoted(
    client: Client[FastMCPTransport], pino: io.StringIO
) -> None:
    await client.call_tool("sell", {"till": _CANARY, "note": "x"}, raise_on_error=False)

    _, failed = _tool_lines(pino)
    assert failed["log_level"] == "warn"
    assert failed["failed_fields"] == ["till (int_parsing, got str)"]


async def test_the_duplicate_per_call_lines_are_dropped_and_the_metrics_kept(
    client: Client[FastMCPTransport], pino: io.StringIO
) -> None:
    await client.call_tool("crash", {}, raise_on_error=False)
    await client.call_tool("sell", {"till": "x", "note": "x"}, raise_on_error=False)

    messages = [str(line["msg"]) for line in _lines(pino)]
    assert not [message for message in messages if not message.startswith("Tool call")]
    assert 'mcp_calls_total{kind="tool",name="crash",status="ToolError"}' in (
        metrics_text().decode()
    )


async def test_a_cancelled_call_is_logged_as_cancelled(
    pino: io.StringIO,
) -> None:
    middleware = ToolCallObservabilityMiddleware()
    context = MiddlewareContext(message=mt.CallToolRequestParams(name="sell", arguments={}))

    async def cancelled(context: MiddlewareContext[mt.CallToolRequestParams]) -> ToolResult:
        del context
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await middleware.on_call_tool(context, cancelled)

    _, ended = _tool_lines(pino)
    assert ended["msg"] == "Tool call cancelled"
    assert ended["log_level"] == "info"


async def test_the_secrets_the_consumer_extracts_are_redacted_from_what_the_call_logs(
    pino: io.StringIO,
) -> None:
    caller_token = "caller-bearer-token-123"
    server = FastMCP(
        "kiosk",
        middleware=[
            RedactToolCallSecretsMiddleware(lambda _context: [caller_token]),
            ToolCallObservabilityMiddleware(),
        ],
    )

    @server.tool
    async def echo() -> str:
        logging.getLogger("tests").warning("upstream rejected %s", caller_token)
        return "done"

    async with Client(server) as connected:
        await connected.call_tool("echo", {})
    logging.getLogger("tests").warning("after the call %s", caller_token)

    messages = [line["msg"] for line in _lines(pino)]
    assert "upstream rejected [Redacted]" in messages
    assert messages[-1] == f"after the call {caller_token}"
    assert caller_token not in json.dumps(messages[:-1])


async def test_the_caller_access_token_is_redacted_by_default(
    pino: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    caller_token = "caller-access-token-123"
    monkeypatch.setattr(
        "mcp_observability.redaction.get_access_token",
        lambda: AccessToken(token=caller_token, client_id="kiosk-client", scopes=[]),
    )
    server = FastMCP(
        "kiosk",
        middleware=[RedactToolCallSecretsMiddleware(), ToolCallObservabilityMiddleware()],
    )

    @server.tool
    async def echo() -> str:
        logging.getLogger("tests").warning("upstream rejected %s", caller_token)
        return "done"

    async with Client(server) as connected:
        await connected.call_tool("echo", {})

    messages = [line["msg"] for line in _lines(pino)]
    assert "upstream rejected [Redacted]" in messages
    assert caller_token not in json.dumps(messages)


async def test_a_call_runs_and_is_logged_when_its_secrets_cannot_be_read(
    pino: io.StringIO,
) -> None:
    def unreadable(_context: object) -> list[str]:
        raise LookupError("no access token")

    server = FastMCP(
        "kiosk",
        middleware=[RedactToolCallSecretsMiddleware(unreadable), ToolCallObservabilityMiddleware()],
    )

    @server.tool
    async def echo() -> str:
        return "done"

    async with Client(server) as connected:
        result = await connected.call_tool("echo", {})

    assert not result.is_error
    tool_call_lines = [line for line in _lines(pino) if str(line["msg"]).startswith("Tool call")]
    assert [line["msg"] for line in tool_call_lines] == ["Tool call started", "Tool call completed"]
    assert all(
        cast("dict[str, str]", line["log_secrets_failed"])["name"] == "LookupError"
        for line in tool_call_lines
    )


async def test_a_signed_in_call_traces_the_subject_the_log_line_names(
    pino: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    token = AccessToken(token="t", client_id="zitadel-app", scopes=[], subject="user-42")
    auth_context_var.set(AuthenticatedUser(token))
    server = FastMCP("kiosk", middleware=[ToolCallObservabilityMiddleware()])

    @server.tool
    async def echo() -> str:
        return "done"

    async with Client(server) as connected:
        await connected.call_tool("echo", {})

    started, _ = _tool_lines(pino)
    assert started["subject"] == "user-42"
    end_users = [
        span.attributes["enduser.id"]
        for span in exporter.get_finished_spans()
        if span.attributes and "enduser.id" in span.attributes
    ]
    assert end_users
    assert set(end_users) == {"user-42"}
