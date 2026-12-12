import hashlib
import io
import json
import logging
import socket
import threading
import time
from collections.abc import Iterator
from typing import NamedTuple
from typing import Never
from typing import cast
from typing import override

import httpx
import pytest
import uvicorn
from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.transports import StreamableHttpTransport
from mcp_configs import LoggingSettings
from opentelemetry.sdk.trace import TracerProvider
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from mcp_observability import RequestIdMiddleware
from mcp_observability import SecretRedaction
from mcp_observability import configure_logging
from mcp_observability import metrics_text
from mcp_observability import mount_ops_routes
from mcp_observability import observability_http_middleware
from mcp_observability import observability_mcp_middleware

_log = logging.getLogger("tests.correlation")
_SESSION_ID = "6f1c0b2e9d8a4c7b8e5f3a2d1c0b9a87"
_OTHER_SESSION_ID = "0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a"


def _sha256_prefix(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


@pytest.fixture(autouse=True)
def root_handlers() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    root.handlers = []
    yield
    root.handlers, root.level = handlers, level
    logging.getLogger("uvicorn.access").filters.clear()
    # `ToolCallObservabilityMiddleware` installs one, which hides later tests' call-metric lines.
    logging.getLogger("mcp_observability").filters.clear()


def _lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    return [
        cast(dict[str, object], json.loads(line)) for line in capsys.readouterr().err.splitlines()
    ]


def _logging_app() -> TestClient:
    async def handle(_: Request) -> PlainTextResponse:
        _log.info("Handled a request")
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/", handle)], middleware=[Middleware(RequestIdMiddleware)])
    return TestClient(app)


class TestOutsideAnyRequest:
    def test_a_line_carries_the_id_of_the_process_boot(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(LoggingSettings(), own_loggers=("tests",))

        _log.info("Started")
        _log.info("Still starting")

        first, second = _lines(capsys)
        assert str(first["correlation_id"]).startswith("boot-")
        assert second["correlation_id"] == first["correlation_id"]
        assert "http_request_id" not in first
        assert "request_id" not in first
        assert "session_id_hash" not in first

    def test_a_line_in_a_span_carries_its_trace(self, capsys: pytest.CaptureFixture[str]) -> None:
        configure_logging(LoggingSettings(), own_loggers=("tests",))
        tracer = TracerProvider().get_tracer("tests")

        with tracer.start_as_current_span("work") as span:
            _log.info("Worked")

        (line,) = _lines(capsys)
        assert line["correlation_id"] == format(span.get_span_context().trace_id, "032x")


class TestReservedNames:
    def test_an_extra_named_like_a_correlation_field_is_renamed_outside_any_request(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(LoggingSettings(), own_loggers=("tests",))

        _log.info("Ran a job", extra={"request_id": "job-7", "session_id_hash": "s-1"})

        (line,) = _lines(capsys)
        assert line["extra_request_id"] == "job-7"
        assert line["extra_session_id_hash"] == "s-1"
        assert "request_id" not in line
        assert "session_id_hash" not in line

    def test_a_line_that_cannot_be_built_redacts_the_clients_request_id(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        secret = "kyckr-api-key-0123456789"
        configure_logging(
            LoggingSettings(), own_loggers=("tests",), redaction=SecretRedaction(secrets=(secret,))
        )

        class Unlistable(dict[str, str]):
            @override
            def items(self) -> Never:
                raise RuntimeError("cannot list")

        async def handle(_: Request) -> PlainTextResponse:
            _log.info("Handled a request", extra={"fields": Unlistable(a="1")})
            return PlainTextResponse("ok")

        app = Starlette(routes=[Route("/", handle)], middleware=[Middleware(RequestIdMiddleware)])
        with TestClient(app) as client:
            _ = client.get("/", headers={"x-request-id": f"gw-{secret}"})

        output = capsys.readouterr().err
        assert secret not in output
        (replaced,) = [
            line
            for line in (cast(dict[str, object], json.loads(text)) for text in output.splitlines())
            if line["msg"] == "Log line replaced: formatting failed"
        ]
        assert replaced["http_request_id"] == "gw-[Redacted]"


class TestHttpRequest:
    def test_a_line_outside_any_span_carries_a_generated_request_id(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(LoggingSettings(), own_loggers=("tests",))

        with _logging_app() as client:
            _ = client.get("/")

        (line,) = [line for line in _lines(capsys) if line["msg"] == "Handled a request"]
        assert str(line["http_request_id"]).startswith("req-")
        assert line["correlation_id"] == line["http_request_id"]

    def test_the_gateways_request_id_is_kept(self, capsys: pytest.CaptureFixture[str]) -> None:
        configure_logging(LoggingSettings(), own_loggers=("tests",))

        with _logging_app() as client:
            _ = client.get("/", headers={"x-request-id": "gw-7f3a"})

        (line,) = [line for line in _lines(capsys) if line["msg"] == "Handled a request"]
        assert line["http_request_id"] == "gw-7f3a"

    def test_a_gateway_request_id_holding_a_query_loses_its_values(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(LoggingSettings(), own_loggers=("tests",))

        with _logging_app() as client:
            _ = client.get("/", headers={"x-request-id": "gw?code=opaque-oauth-value"})

        (line,) = [line for line in _lines(capsys) if line["msg"] == "Handled a request"]
        assert line["http_request_id"] == "gw?code=[Redacted]"
        assert line["correlation_id"] == "gw?code=[Redacted]"

    def test_a_line_in_an_mcp_session_carries_a_hash_of_its_session_id_never_the_id(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(LoggingSettings(), own_loggers=("tests",))
        mcp = FastMCP("Sessions")

        @mcp.custom_route("/ping", methods=["GET"])
        async def ping(_: Request) -> PlainTextResponse:
            _log.info("Pinged")
            return PlainTextResponse("pong")

        app = mcp.http_app(transport="streamable-http", middleware=observability_http_middleware())
        with TestClient(app) as client:
            _ = client.get("/ping", headers={"mcp-session-id": _SESSION_ID})
            _ = client.get("/ping", headers={"mcp-session-id": _SESSION_ID})
            _ = client.get("/ping", headers={"mcp-session-id": _OTHER_SESSION_ID})
            _ = client.get("/ping")

        lines = [line for line in _lines(capsys) if line["msg"] == "Pinged"]
        first, again, other, without = lines
        assert first["session_id_hash"] == _sha256_prefix(_SESSION_ID)
        assert again["session_id_hash"] == first["session_id_hash"]
        assert other["session_id_hash"] == _sha256_prefix(_OTHER_SESSION_ID)
        assert "session_id_hash" not in without
        assert all("session_id" not in line for line in lines)
        assert _SESSION_ID not in json.dumps(lines)
        assert _OTHER_SESSION_ID not in json.dumps(lines)

    def test_a_long_gateway_request_id_is_cut_to_128_characters(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(LoggingSettings(), own_loggers=("tests",))

        with _logging_app() as client:
            _ = client.get("/", headers={"x-request-id": "g" * 500})

        (line,) = [line for line in _lines(capsys) if line["msg"] == "Handled a request"]
        assert line["http_request_id"] == "g" * 128


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return cast(int, probe.getsockname()[1])


class _Served(NamedTuple):
    url: str
    output: io.StringIO

    def lines(self) -> list[dict[str, object]]:
        return [
            cast(dict[str, object], json.loads(line))
            for line in self.output.getvalue().splitlines()
        ]


@pytest.fixture
def served() -> Iterator[_Served]:
    """A FastMCP server with the default lists, served by uvicorn with its access log on. Its
    lines go to a buffer of their own: the server thread outlives the test's captured stderr."""
    configure_logging(LoggingSettings(), own_loggers=("tests",))
    output = io.StringIO()
    (handler,) = logging.getLogger().handlers
    assert isinstance(handler, logging.StreamHandler)
    _ = cast(logging.StreamHandler[io.StringIO], handler).setStream(output)
    mcp = FastMCP("Correlation", middleware=observability_mcp_middleware())
    mount_ops_routes(mcp)

    @mcp.tool
    def sell(item: str) -> str:
        _log.info("Sold an item")
        return item

    app = mcp.http_app(transport="streamable-http", middleware=observability_http_middleware())
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_config=None, access_log=True))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "uvicorn did not start"
        time.sleep(0.05)
    yield _Served(f"http://127.0.0.1:{port}", output)
    server.should_exit = True
    thread.join(timeout=10)


class TestBootedServer:
    async def test_every_line_of_a_tool_call_and_its_access_line_carry_the_gateways_id(
        self, served: _Served
    ) -> None:
        transport = StreamableHttpTransport(f"{served.url}/mcp", headers={"x-request-id": "gw-91"})
        async with Client(transport) as client:
            _ = await client.call_tool("sell", {"item": "tea"})

        lines = served.lines()
        (sold,) = [line for line in lines if line["msg"] == "Sold an item"]
        assert sold["http_request_id"] == "gw-91"
        assert sold["correlation_id"] == f"mcp-{sold['request_id']}"
        (completed,) = [line for line in lines if line["msg"] == "Tool call completed"]
        assert completed["request_id"] == sold["request_id"]
        access = [line for line in lines if line["context"] == "uvicorn.access"]
        assert access
        assert {line.get("http_request_id") for line in access} == {"gw-91"}

    def test_a_tool_call_in_a_session_carries_its_own_request_id_not_the_sessions_first(
        self, served: _Served
    ) -> None:
        headers = {
            "accept": "application/json, text/event-stream",
            "content-type": "application/json",
            "mcp-protocol-version": "2025-11-25",
        }
        with httpx.Client(base_url=served.url, headers=headers) as http:
            opened = http.post(
                "/mcp",
                headers={"x-request-id": "gw-initialize"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "tests", "version": "1"},
                    },
                },
            )
            session = {"mcp-session-id": opened.headers["mcp-session-id"]}
            _ = http.post(
                "/mcp",
                headers={**session, "x-request-id": "gw-initialized"},
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            )
            _ = http.post(
                "/mcp",
                headers={**session, "x-request-id": "gw-call"},
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "sell", "arguments": {"item": "tea"}},
                },
            )

        (sold,) = [line for line in served.lines() if line["msg"] == "Sold an item"]
        assert sold["http_request_id"] == "gw-call"
        assert sold["session_id_hash"] == _sha256_prefix(session["mcp-session-id"])
        assert session["mcp-session-id"] not in json.dumps(sold)
        assert sold["request_id"] == "2"

    async def test_a_tool_call_joins_the_trace_of_the_callers_traceparent(
        self, served: _Served
    ) -> None:
        trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
        traceparent = f"00-{trace_id}-00f067aa0ba902b7-01"
        transport = StreamableHttpTransport(
            f"{served.url}/mcp", headers={"traceparent": traceparent}
        )
        async with Client(transport) as client:
            _ = await client.call_tool("sell", {"item": "tea"})

        (sold,) = [line for line in served.lines() if line["msg"] == "Sold an item"]
        assert sold["correlation_id"] == trace_id
        assert sold["trace_id"] == trace_id

    async def test_the_ops_routes_answer_and_a_tool_call_is_counted(self, served: _Served) -> None:
        async with Client(StreamableHttpTransport(f"{served.url}/mcp")) as client:
            _ = await client.call_tool("sell", {"item": "tea"})

        assert httpx.get(f"{served.url}/probe").json() == {"status": "ok"}
        assert 'mcp_calls_total{kind="tool",name="sell",status="ok"}' in metrics_text().decode()
