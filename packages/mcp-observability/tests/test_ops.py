import asyncio
import logging
from collections.abc import Sequence
from typing import override

import mcp.types as mt
import pytest
from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.resources import ResourceTemplate
from fastmcp.server.middleware import CallNext
from fastmcp.server.middleware import Middleware as McpMiddleware
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools import Tool
from fastmcp.tools import ToolResult
from fastmcp.utilities.versions import VersionSpec
from mcp.shared.exceptions import MCPError
from starlette.testclient import TestClient

from mcp_observability import REGISTRY
from mcp_observability import McpCallMetricsMiddleware
from mcp_observability import MetricNamespace
from mcp_observability import metrics_text
from mcp_observability import mount_ops_routes
from mcp_observability import setup_ops


@pytest.fixture
def server() -> FastMCP:
    mcp = FastMCP(name="Kiosk")

    @mcp.tool
    def greet(name: str) -> str:
        """Greet someone."""
        return f"hello {name}"

    @mcp.tool
    def fail() -> str:
        """Always fails."""
        raise ToolError("no")

    @mcp.tool
    def crash() -> str:
        """Always breaks."""
        raise RuntimeError("bug")

    return mcp


@pytest.fixture
def client(server: FastMCP) -> TestClient:
    middleware = setup_ops(server)
    return TestClient(server.http_app(transport="streamable-http", middleware=[middleware]))


@pytest.mark.parametrize(("path", "status"), [("/probe", "ok"), ("/health", "healthy")])
def test_the_probes_answer(client: TestClient, path: str, status: str) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.json() == {"status": status}


def test_metrics_count_http_requests_but_not_the_ops_routes(client: TestClient) -> None:
    client.get("/probe")
    client.get("/missing")

    text = client.get("/metrics").text

    assert 'python_http_requests_total{method="GET",path="unmatched",status_code="404"}' in text
    assert 'path="/probe"' not in text
    assert "text/plain" in client.get("/metrics").headers["content-type"]


async def test_every_tool_call_is_counted_with_its_outcome(server: FastMCP) -> None:
    setup_ops(server)

    async with Client(server) as client:
        await client.call_tool("greet", {"name": "Ada"})
        with pytest.raises(ToolError):
            await client.call_tool("fail", {})

    text = metrics_text().decode()
    assert 'mcp_calls_total{kind="tool",name="greet",status="ok"}' in text
    assert 'mcp_calls_total{kind="tool",name="fail",status="ToolError"}' in text
    assert 'mcp_call_duration_seconds_count{kind="tool",name="greet"}' in text


async def test_a_call_to_a_name_the_server_does_not_have_is_counted_under_one_name(
    server: FastMCP,
) -> None:
    setup_ops(server)

    async with Client(server) as client:
        for name in ("aaa1", "aaa2"):
            with pytest.raises(ToolError):
                await client.call_tool(name, {})
        with pytest.raises(MCPError):
            await client.get_prompt("missing-prompt")

    text = metrics_text().decode()
    assert 'mcp_calls_total{kind="tool",name="<unknown>",status="NotFoundError"} 2.0' in text
    assert 'mcp_calls_total{kind="prompt",name="<unknown>"' in text
    assert "aaa1" not in text
    assert "missing-prompt" not in text


async def test_a_name_the_server_does_not_have_is_looked_up_only_by_fastmcp(
    server: FastMCP, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_ops(server)
    looked_up: list[str] = []
    get_tool = server.get_tool

    async def counted_get_tool(name: str, version: VersionSpec | None = None) -> Tool | None:
        looked_up.append(name)
        return await get_tool(name, version)

    monkeypatch.setattr(server, "get_tool", counted_get_tool)

    async with Client(server) as client:
        with pytest.raises(ToolError):
            await client.call_tool("aaa3", {})

    assert looked_up == ["aaa3"]


async def test_a_resource_read_lists_the_templates_once_for_many_reads(
    server: FastMCP, monkeypatch: pytest.MonkeyPatch
) -> None:
    @server.resource("kiosk://orders/{order_id}")
    def order(order_id: str) -> str:
        return order_id

    setup_ops(server)
    listings: list[None] = []
    list_resource_templates = server.list_resource_templates

    async def counted_listing(*, run_middleware: bool = True) -> Sequence[ResourceTemplate]:
        listings.append(None)
        return await list_resource_templates(run_middleware=run_middleware)

    monkeypatch.setattr(server, "list_resource_templates", counted_listing)

    async with Client(server) as client:
        for order_id in ("o-1", "o-2", "o-3"):
            await client.read_resource(f"kiosk://orders/{order_id}")

    assert len(listings) == 1
    text = metrics_text().decode()
    assert 'mcp_calls_total{kind="resource",name="kiosk://orders/{order_id}",status="ok"}' in text


async def test_a_template_listing_that_failed_is_not_retried_on_the_next_read(
    server: FastMCP, monkeypatch: pytest.MonkeyPatch
) -> None:
    @server.resource("stall://orders/{order_id}")
    def order(order_id: str) -> str:
        return order_id

    setup_ops(server)
    listings: list[None] = []

    async def failing_listing(*, run_middleware: bool = True) -> Sequence[ResourceTemplate]:
        del run_middleware
        listings.append(None)
        raise RuntimeError("upstream down")

    monkeypatch.setattr(server, "list_resource_templates", failing_listing)

    async with Client(server) as client:
        for order_id in ("o-4", "o-5"):
            await client.read_resource(f"stall://orders/{order_id}")

    assert len(listings) == 1
    assert 'mcp_calls_total{kind="resource",name="stall://",status="ok"}' in metrics_text().decode()


class _Relay(McpMiddleware):
    """Serves `relayed` without the server listing it, like a proxy whose tools only resolve
    for the caller a later middleware signs in."""

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        if context.message.name == "relayed":
            return ToolResult(content="relayed")
        return await call_next(context)


async def test_a_call_that_succeeded_keeps_its_name_when_the_server_cannot_look_it_up(
    server: FastMCP,
) -> None:
    setup_ops(server)
    server.add_middleware(_Relay())

    async with Client(server) as client:
        await client.call_tool("relayed", {})

    assert 'mcp_calls_total{kind="tool",name="relayed",status="ok"}' in metrics_text().decode()


async def test_a_cancelled_call_is_counted_as_cancelled_under_the_unresolved_name() -> None:
    async def cancelled(context: MiddlewareContext[mt.CallToolRequestParams]) -> ToolResult:
        del context
        raise asyncio.CancelledError

    context = MiddlewareContext(
        message=mt.CallToolRequestParams(name="cancelled-anything", arguments={}),
        method="tools/call",
    )

    with pytest.raises(asyncio.CancelledError):
        await McpCallMetricsMiddleware().on_call_tool(context, cancelled)

    text = metrics_text().decode()
    assert 'mcp_calls_total{kind="tool",name="<unknown>",status="CancelledError"}' in text
    assert "cancelled-anything" not in text


async def test_a_resource_read_is_counted_under_its_template_or_scheme_and_a_failed_one_unknown(
    server: FastMCP,
) -> None:
    @server.resource("kiosk://menu")
    def menu() -> str:
        return "tea"

    @server.resource("kiosk://orders/{order_id}")
    def order(order_id: str) -> str:
        return order_id

    setup_ops(server)

    async with Client(server) as client:
        await client.read_resource("kiosk://menu")
        await client.read_resource("kiosk://orders/customer-4711")
        with pytest.raises(MCPError):
            await client.read_resource("aaa1://customer-4712")

    text = metrics_text().decode()
    assert 'mcp_calls_total{kind="resource",name="kiosk://",status="ok"} 1.0' in text
    assert 'mcp_calls_total{kind="resource",name="kiosk://orders/{order_id}",status="ok"}' in text
    assert 'mcp_calls_total{kind="resource",name="<unknown>"' in text
    for sent in ("menu", "customer-4711", "customer-4712", "aaa1"):
        assert sent not in text


async def test_a_failed_call_is_logged_once_with_its_exception_out_of_the_message(
    server: FastMCP, caplog: pytest.LogCaptureFixture
) -> None:
    setup_ops(server)

    with caplog.at_level(logging.INFO):
        async with Client(server) as client:
            await client.call_tool("fail", {}, raise_on_error=False)
            await client.call_tool("crash", {}, raise_on_error=False)

    outcomes = [
        (record.levelno, record.getMessage(), record.exc_info is not None)
        for record in caplog.records
        if record.name == "mcp_observability"
    ]
    assert outcomes == [
        (logging.WARNING, "tool 'fail' failed", True),
        (logging.WARNING, "tool 'crash' failed", True),
    ]


async def test_setting_up_twice_mounts_and_counts_once(server: FastMCP) -> None:
    setup_ops(server)
    middleware = setup_ops(server)
    mount_ops_routes(server)
    before = _tool_calls("greet")

    async with Client(server) as client:
        await client.call_tool("greet", {"name": "Ada"})

    assert _tool_calls("greet") - before == 1
    assert sum(isinstance(added, McpCallMetricsMiddleware) for added in server.middleware) == 1
    app = server.http_app(transport="streamable-http", middleware=[middleware])
    assert [getattr(route, "path", None) for route in app.routes].count("/probe") == 1


def _tool_calls(name: str) -> float:
    value = REGISTRY.get_sample_value(
        "mcp_calls_total", {"kind": "tool", "name": name, "status": "ok"}
    )
    return value or 0.0


def test_a_metric_of_the_mcps_own_is_served_under_its_prefix() -> None:
    MetricNamespace("kiosk").counter("visits_total", "Visits", ["door"]).labels(door="front").inc()

    assert 'kiosk_visits_total{door="front"} 1.0' in metrics_text().decode()
