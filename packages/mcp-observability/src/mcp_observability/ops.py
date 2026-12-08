"""The routes Kubernetes and Prometheus call, and the metrics of every MCP call."""

import logging
import time
import weakref
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Sequence
from functools import partial
from typing import override
from urllib.parse import urlsplit

import mcp_types as mt
from fastmcp import FastMCP
from fastmcp.exceptions import NotFoundError
from fastmcp.prompts import PromptResult
from fastmcp.resources import ResourceResult
from fastmcp.resources import ResourceTemplate
from fastmcp.server.middleware import CallNext
from fastmcp.server.middleware import Middleware as McpMiddleware
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools import ToolResult
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.responses import PlainTextResponse
from starlette.responses import Response

from mcp_observability.metrics import DURATION_BUCKETS
from mcp_observability.metrics import HttpMetricsMiddleware
from mcp_observability.metrics import MetricNamespace
from mcp_observability.metrics import metrics_text

# Never counted or access-logged. An MCP whose readiness depends on its own backends serves `/ready`
# itself, and Kubernetes calls it as often as the others.
OPS_PATHS = frozenset({"/probe", "/health", "/ready", "/metrics"})

_log = logging.getLogger("mcp_observability")
_mcp_metrics = MetricNamespace("mcp")
_calls = _mcp_metrics.counter("calls_total", "MCP calls", ["kind", "name", "status"])
_call_duration = _mcp_metrics.histogram(
    "call_duration_seconds", "MCP call duration", ["kind", "name"], buckets=DURATION_BUCKETS
)
_mounted: weakref.WeakSet[FastMCP] = weakref.WeakSet()
# The `name` of a call to something the server does not have, and of a resource read that failed.
# The client chooses the name it sends, so labelling it as sent would let any caller mint a metric
# series per name. Angle brackets, so no tool or prompt can be called it.
UNRESOLVED_NAME = "<unknown>"
# A proxy lists its templates upstream on every call, so a resource read's label must not list
# them each time: they are kept for this long, per server.
_TEMPLATES_KEPT_SECONDS = 300.0


def setup_ops(mcp: FastMCP) -> Middleware:
    """Serve `/probe`, `/health` and `/metrics` from `mcp`, count, time and log every tool,
    resource and prompt call, and return the HTTP metrics middleware for the app.

    For an MCP not yet on `mount_ops_routes` and the `observability_*_middleware` lists, which do
    the same in an order the MCP can see. A second call adds neither again, so no call is counted
    twice."""
    mount_ops_routes(mcp)
    if not any(isinstance(middleware, McpCallMetricsMiddleware) for middleware in mcp.middleware):
        mcp.add_middleware(McpCallMetricsMiddleware())
    return http_metrics_middleware()


def mount_ops_routes(mcp: FastMCP) -> None:
    """Serve `/probe`, `/health` and `/metrics` from `mcp`, once however often it is called."""
    if mcp in _mounted:
        return
    _mounted.add(mcp)
    mcp.custom_route("/probe", methods=["GET"])(_probe)
    mcp.custom_route("/health", methods=["GET"])(_health)
    mcp.custom_route("/metrics", methods=["GET"])(_metrics)


def http_metrics_middleware() -> Middleware:
    return Middleware(HttpMetricsMiddleware, excluded_paths=OPS_PATHS | {"/", "/favicon.ico"})


async def _probe(_request: Request) -> Response:
    return JSONResponse({"status": "ok"})


async def _health(_request: Request) -> Response:
    return JSONResponse({"status": "healthy"})


async def _metrics(_request: Request) -> Response:
    return PlainTextResponse(metrics_text(), media_type="text/plain; version=0.0.4; charset=utf-8")


class McpCallMetricsMiddleware(McpMiddleware):
    def __init__(self) -> None:
        super().__init__()
        self._templates: weakref.WeakKeyDictionary[
            FastMCP, tuple[float, Sequence[ResourceTemplate]]
        ] = weakref.WeakKeyDictionary()

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        name = context.message.name
        failed = partial(_resolved, context, partial(_tool_name, name))
        return await _measured(
            "tool", context, call_next, served=partial(_named, name), failed=failed
        )

    @override
    async def on_read_resource(
        self,
        context: MiddlewareContext[mt.ReadResourceRequestParams],
        call_next: CallNext[mt.ReadResourceRequestParams, ResourceResult],
    ) -> ResourceResult:
        served = partial(self._served_resource_name, context, str(context.message.uri))
        return await _measured("resource", context, call_next, served=served, failed=_unresolved)

    async def _served_resource_name[T](self, context: MiddlewareContext[T], uri: str) -> str:
        """A resource read that succeeded, by the template it matched, such as
        `kiosk://orders/{order_id}`, else by its URI's scheme, such as `skill://`. Never by the URI
        itself, which can hold an id or a name, one series each. The caller chooses the URI, so
        only a read that succeeded is labelled from it: the server serves that template or
        scheme."""
        server = context.fastmcp_context.fastmcp if context.fastmcp_context is not None else None
        try:
            templates = await self._server_templates(server) if server is not None else ()
            template = next((t.uri_template for t in templates if t.matches(uri) is not None), None)
        except Exception as error:  # noqa: BLE001 - the scheme still labels the read
            _log.warning("MCP call metric template lookup failed", exc_info=error)
            template = None
        if template is not None:
            return template
        scheme = urlsplit(uri).scheme.lower()
        return f"{scheme}://" if scheme else UNRESOLVED_NAME

    async def _server_templates(self, server: FastMCP) -> Sequence[ResourceTemplate]:
        now = time.monotonic()
        kept = self._templates.get(server)
        if kept is not None and now - kept[0] < _TEMPLATES_KEPT_SECONDS:
            return kept[1]
        try:
            templates = await server.list_resource_templates(run_middleware=False)
        except Exception:
            # Kept too, or an upstream that fails to list would be asked again on every read.
            self._templates[server] = (now, ())
            raise
        self._templates[server] = (now, templates)
        return templates

    @override
    async def on_get_prompt(
        self,
        context: MiddlewareContext[mt.GetPromptRequestParams],
        call_next: CallNext[mt.GetPromptRequestParams, PromptResult],
    ) -> PromptResult:
        name = context.message.name
        failed = partial(_resolved, context, partial(_prompt_name, name))
        return await _measured(
            "prompt", context, call_next, served=partial(_named, name), failed=failed
        )


async def _named(name: str) -> str:
    return name


async def _unresolved(_failure: Exception) -> str:
    return UNRESOLVED_NAME


async def _resolved[T](
    context: MiddlewareContext[T],
    lookup: Callable[[FastMCP], Awaitable[str | None]],
    failure: Exception,
) -> str:
    """The name a failed call resolves to on the server, or `UNRESOLVED_NAME`. Looked up only
    when the call failed: one that succeeded was served, so its name is one the server has, while
    a failed one can name anything the caller sent. Not looked up when the server already said it
    has no such name, since a proxy would list its tools upstream again. Never raises: a label
    must not fail the call it labels."""
    server = context.fastmcp_context.fastmcp if context.fastmcp_context is not None else None
    if server is None or isinstance(failure, NotFoundError):
        return UNRESOLVED_NAME
    try:
        return await lookup(server) or UNRESOLVED_NAME
    except Exception as error:  # noqa: BLE001 - the call goes on whatever the lookup raised
        _log.warning("MCP call metric name lookup failed", exc_info=error)
        return UNRESOLVED_NAME


async def _tool_name(name: str, server: FastMCP) -> str | None:
    return name if await server.get_tool(name) is not None else None


async def _prompt_name(name: str, server: FastMCP) -> str | None:
    return name if await server.get_prompt(name) is not None else None


async def _measured[T, R](
    kind: str,
    context: MiddlewareContext[T],
    call_next: CallNext[T, R],
    *,
    served: Callable[[], Awaitable[str]],
    failed: Callable[[Exception], Awaitable[str]],
) -> R:
    """Times and counts the call under the name `served` or `failed` gives, after it finished."""
    start = time.perf_counter()
    failure: BaseException | None = None
    try:
        return await call_next(context)
    except BaseException as error:
        failure = error
        raise
    finally:
        elapsed = time.perf_counter() - start
        if failure is None:
            name = await served()
        elif isinstance(failure, Exception):
            name = await failed(failure)
        else:
            # Cancelled: nothing may be awaited in this scope, and the call was never served.
            name = UNRESOLVED_NAME
        status = "ok" if failure is None else type(failure).__name__
        _call_duration.labels(kind=kind, name=name).observe(elapsed)
        _calls.labels(kind=kind, name=name, status=status).inc()
        extra = {
            "kind": kind,
            "operation": name,
            "status": status,
            "duration_ms": round(elapsed * 1000, 2),
        }
        if failure is None:
            _log.info("%s '%s' completed", kind, name, extra=extra)
        else:
            # FastMCP already logs the traceback; the message can quote the input, so it stays in
            # `exc_info`, which the output handler cleans.
            _log.warning("%s '%s' failed", kind, name, exc_info=failure, extra=extra)
