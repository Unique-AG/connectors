"""One line when a tool call starts and one when it ends, with what `@trace_arguments` declared."""

import asyncio
import logging
import time
from typing import override

import httpx
import mcp_types as mt
from fastmcp.server import telemetry
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import CallNext
from fastmcp.server.middleware import Middleware
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools import ToolResult

from mcp_observability.failures import failure_level
from mcp_observability.logging import add_filter_once
from mcp_observability.trace_declarations import tool_call_record

_log = logging.getLogger("mcp_observability.tool_calls")
_MAX_TOOL_NAME = 64
_fastmcp_auth_span_attributes = telemetry.get_auth_span_attributes


def _auth_span_attributes() -> dict[str, str]:
    """FastMCP sets `enduser.id` to the OAuth client id, which is the same for every user."""
    attributes = _fastmcp_auth_span_attributes()
    subject = _subject()
    if subject is None:
        attributes.pop("enduser.id", None)
    else:
        attributes["enduser.id"] = subject
    return attributes


class ToolCallObservabilityMiddleware(Middleware):
    """Logs one `started` and one `completed`, `failed` or `cancelled` line per tool call, a failure
    at its `failure_level` with its type and status code, and its text only on a DEBUG line after
    it. Make it the outermost FastMCP middleware, after only
    `RedactToolCallSecretsMiddleware`: it drops FastMCP's own per-call lines, which repeat these
    and can quote the input."""

    def __init__(self) -> None:
        super().__init__()
        telemetry.get_auth_span_attributes = _auth_span_attributes
        add_filter_once("fastmcp.server.server", _FastMcpToolCallLines)
        add_filter_once("mcp_observability", _OpsToolCallLines)

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        tool = context.message.name[:_MAX_TOOL_NAME]
        base: dict[str, object] = {
            "tool": tool,
            "argument_names": sorted((context.message.arguments or {}).keys()),
            "subject": _subject(),
        }
        started = time.monotonic()
        with tool_call_record() as declared:
            _log.info("Tool call started", extra=base)
            try:
                result = await call_next(context)
            except asyncio.CancelledError:
                _log.info(
                    "Tool call cancelled",
                    extra={**base, **declared, "duration_ms": _ms(started)},
                )
                raise
            except Exception as error:
                _log.log(
                    failure_level(error),
                    "Tool call failed",
                    exc_info=error,
                    extra={
                        **base,
                        **declared,
                        **_status_code(error),
                        "duration_ms": _ms(started),
                    },
                )
                _log.debug("Tool call error details", exc_info=error, extra={"tool": tool})
                raise
            _log.info(
                "Tool call completed", extra={**base, **declared, "duration_ms": _ms(started)}
            )
            return result


class _FastMcpToolCallLines(logging.Filter):
    @override
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.msg
        return not (
            isinstance(message, str)
            and message.startswith(("Error calling tool", "Invalid arguments for tool"))
        )


class _OpsToolCallLines(logging.Filter):
    @override
    def filter(self, record: logging.LogRecord) -> bool:
        return getattr(record, "kind", None) != "tool" or not hasattr(record, "duration_ms")


def _subject() -> str | None:
    """Our internal user id. Absent outside a request."""
    try:
        token = get_access_token()
    except RuntimeError:
        return None
    return token.subject if token is not None else None


def _status_code(error: BaseException) -> dict[str, int]:
    """The HTTP status of `error` or of an error it was raised from, as FastMCP wraps one."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        status = (
            current.response.status_code
            if isinstance(current, httpx.HTTPStatusError)
            else getattr(current, "status_code", None)
        )
        if type(status) is int:
            return {"status_code": status}
        current = current.__cause__
    return {}


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 1)
