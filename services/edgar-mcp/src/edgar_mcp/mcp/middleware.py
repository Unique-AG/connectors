# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

from typing import override

from fastmcp.server.http import HostOriginGuardMiddleware
from fastmcp.server.middleware import CallNext
from fastmcp.server.middleware import Middleware as McpMiddleware
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools import ToolResult
from mcp_configs import ServerSettings
from mcp_observability import observability_http_middleware
import mcp_types as mt
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

from edgar_mcp.shared import call_deadline

OPS_PATHS = frozenset({"/probe", "/health", "/metrics", "/ready"})
# The MCP Hub stops a tool call at 30 s. Ending ours sooner leaves time to answer why.
_TOOL_CALL_SECONDS = 25


def http_middleware(settings: ServerSettings) -> list[Middleware]:
    """The request id, the bearer token redacted from every line and the HTTP metrics, then the
    host and origin guard, then CORS.

    Add the MCP's own HTTP middleware at the end. MCP-level middleware, which sees tool calls
    rather than HTTP requests, goes in the server's `FastMCP(middleware=[...])`.
    """
    return [
        *observability_http_middleware(),
        Middleware(
            _OpsExemptGuard,
            allowed_hosts=settings.allowed_hosts,
            allowed_origins=[settings.base_url, *settings.allowed_origins],
            mode="strict",
        ),
        Middleware(
            CORSMiddleware,
            allow_origins=settings.allowed_origins,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Mcp-Protocol-Version",
                "Mcp-Method",
                "Mcp-Name",
                "Mcp-Session-Id",
            ],
            # A browser client reads the auth pointer of a 401 from WWW-Authenticate.
            expose_headers=["WWW-Authenticate", "Mcp-Session-Id"],
        ),
    ]


class _OpsExemptGuard(HostOriginGuardMiddleware):
    """Kubernetes probes and Prometheus reach the pod by IP, so the ops routes skip the guard."""

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] in OPS_PATHS:
            await self.app(scope, receive, send)
        else:
            await super().__call__(scope, receive, send)


class CallDeadlineMiddleware(McpMiddleware):
    """Gives each tool call `_TOOL_CALL_SECONDS`, which its SEC requests keep to together."""

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        with call_deadline(_TOOL_CALL_SECONDS):
            return await call_next(context)
