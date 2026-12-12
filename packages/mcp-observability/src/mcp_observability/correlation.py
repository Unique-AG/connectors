"""The ids that group a log line with the rest of its request, with or without a span.

Same fallback as `services/teams-mcp/src/app.module.ts`: the trace, else the MCP message, else the
HTTP request, else the process boot.
"""

import hashlib
import uuid
from collections.abc import Iterable
from collections.abc import Sequence
from contextvars import ContextVar
from typing import cast

from fastmcp.server.dependencies import get_context
from fastmcp.server.dependencies import get_http_request
from opentelemetry import trace
from starlette.types import ASGIApp
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

# The id of a line logged before any request, such as at startup.
_BOOT_ID = f"boot-{uuid.uuid4().hex}"
# A gateway's own id is kept, so both systems' lines join. It is the client's to choose, so capped.
_FORWARDED_HEADER = b"x-request-id"
_MAX_FORWARDED_LENGTH = 128

_http_request_id: ContextVar[str | None] = ContextVar("http_request_id", default=None)


class RequestIdMiddleware:
    """ASGI middleware that gives every HTTP request an id, the gateway's `x-request-id` when it
    sends one, for every line logged while it is handled. List it first.

    Trap: the id is set and never reset. uvicorn writes the access line after the app returns, in
    the same task, and that line needs the id too. The task's context ends with the request.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app: ASGIApp = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            _ = _http_request_id.set(_forwarded_id(scope) or f"req-{uuid.uuid4().hex}")
        await self._app(scope, receive, send)


# The fields `correlation_fields` can write, reserved on every line, with a value or without.
CORRELATION_FIELDS = frozenset(
    {"correlation_id", "request_id", "session_id_hash", "http_request_id"}
)
_SESSION_ID_HASH_LENGTH = 16


def correlation_fields() -> dict[str, str]:
    """`correlation_id` on every line, and the MCP request id, a hash of the MCP session id and the
    HTTP request id when the line is logged inside one. Never raises: it runs for every line."""
    request_id = _mcp_request_id()
    session_id = _mcp_session_id()
    http_request_id = _http_request_id.get()
    return {
        "correlation_id": _correlation_id(request_id, http_request_id),
        **({"request_id": request_id} if request_id is not None else {}),
        **({"session_id_hash": _session_id_hash(session_id)} if session_id is not None else {}),
        **({"http_request_id": http_request_id} if http_request_id is not None else {}),
    }


def _session_id_hash(session_id: str) -> str:
    """The session id is a bearer handle: whoever has it can use the session. Not
    `identifiable_value`, which writes the value itself when diagnostics are disclosed."""
    return hashlib.sha256(session_id.encode()).hexdigest()[:_SESSION_ID_HASH_LENGTH]


def _correlation_id(request_id: str | None, http_request_id: str | None) -> str:
    span = trace.get_current_span().get_span_context()
    if span.is_valid:
        return format(span.trace_id, "032x")
    if request_id is not None:
        return f"mcp-{request_id}"
    return http_request_id or _BOOT_ID


def _mcp_request_id() -> str | None:
    try:
        return get_context().request_id
    except Exception:  # noqa: BLE001 - outside an MCP request there is none, whatever it raises
        return None


def _mcp_session_id() -> str | None:
    """From the header, not `Context.session_id`, which makes one up when the session has none,
    as on `initialize`, and would name a session the transport never knew."""
    try:
        return get_http_request().headers.get("mcp-session-id")
    except Exception:  # noqa: BLE001 - outside an HTTP request there is none, whatever it raises
        return None


def _forwarded_id(scope: Scope) -> str | None:
    headers = cast(Iterable[Sequence[bytes]], scope.get("headers", ()))
    for name, value in headers:
        if name == _FORWARDED_HEADER:
            forwarded = value.decode("latin-1").strip()
            return forwarded[:_MAX_FORWARDED_LENGTH] or None
    return None
