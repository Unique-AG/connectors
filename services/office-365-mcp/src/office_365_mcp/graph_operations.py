from asyncio import CancelledError
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import override

import fastmcp
from fastmcp.exceptions import ToolError
from fastmcp.exceptions import ValidationError as ArgumentsRejected
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import InputRequiredToolResult, ToolResult
from mcp.types import CallToolRequestParams
from mcp_observability import MetricNamespace

from office_365_mcp.graph_client import GraphFailure, measured_graph_operation
from office_365_mcp.shared.seam import TokenExchangeFailed

__all__ = [
    "TOOL_OUTCOMES",
    "TOOL_OUTCOMES_TOTAL",
    "GraphOperationMiddleware",
    "is_refusal",
    "start_tool_outcomes",
]

_TOOL_REFUSALS: tuple[type[Exception], ...] = (ToolError, ArgumentsRejected)

TOOL_OUTCOMES_TOTAL = "tool_outcomes_total"
TOOL_OUTCOMES: tuple[str, ...] = (
    "ok",
    "asked",
    "refused",
    "arguments",
    "graph",
    "token",
    "error",
    "cancelled",
)

_outcomes = MetricNamespace("tool").counter(
    TOOL_OUTCOMES_TOTAL.removeprefix("tool_"),
    (
        "MCP tool calls by how they ended. `asked` returned a question for a person to confirm. "
        "`refused` is a refusal the tool raised on purpose, such as a malformed handle. "
        "`arguments` is a call whose arguments do not match the tool's input schema. `graph` "
        "is a refusal or failure with a Graph failure in its cause chain. `token` is a call that "
        "got no Graph token. `error` is any other exception, or a result that the tool returned "
        "as an error. "
        "`cancelled` is a call that the client or the server cancelled."
    ),
    ["operation", "outcome"],
)

_FASTMCP_PACKAGE = Path(fastmcp.__file__).parent


def start_tool_outcomes(operations: Iterable[str]) -> None:
    for operation in operations:
        for outcome in TOOL_OUTCOMES:
            _ = _outcomes.labels(operation=operation, outcome=outcome)


def _causes(error: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__


def _context_and_causes(error: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    waiting: list[BaseException] = [error]
    while waiting:
        current = waiting.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        waiting.extend(
            link for link in (current.__cause__, current.__context__) if link is not None
        )


def _raised_by_fastmcp(error: BaseException) -> bool:
    trace = error.__traceback__
    if trace is None:
        return False
    while trace.tb_next is not None:
        trace = trace.tb_next
    return Path(trace.tb_frame.f_code.co_filename).is_relative_to(_FASTMCP_PACKAGE)


def _ending(error: Exception) -> BaseException:
    if isinstance(error, ToolError) and _raised_by_fastmcp(error) and error.__cause__ is not None:
        return error.__cause__
    return error


def is_refusal(error: Exception) -> bool:
    return isinstance(_ending(error), _TOOL_REFUSALS)


def _outcome(error: Exception) -> str:
    ending = _ending(error)
    if any(isinstance(cause, TokenExchangeFailed) for cause in _causes(ending)):
        return "token"
    if any(isinstance(cause, GraphFailure) for cause in _causes(ending)):
        return "graph"
    if isinstance(ending, ArgumentsRejected):
        return "arguments"
    if isinstance(ending, ToolError) and not _raised_by_fastmcp(ending):
        graph_behind = any(isinstance(cause, GraphFailure) for cause in _context_and_causes(ending))
        return "graph" if graph_behind else "refused"
    return "error"


class GraphOperationMiddleware(Middleware):
    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        name = context.message.name
        fastmcp_context = context.fastmcp_context
        assert fastmcp_context is not None, "tools/call reached middleware with no server context"
        # The client chooses the name. Counting one the server does not have would mint a series
        # per name in every metric below.
        if await fastmcp_context.fastmcp.get_tool(name) is None:
            return await call_next(context)
        try:
            with measured_graph_operation(name, is_refusal=is_refusal):
                result = await call_next(context)
        except CancelledError:
            _outcomes.labels(operation=name, outcome="cancelled").inc()
            raise
        except Exception as error:
            _outcomes.labels(operation=name, outcome=_outcome(error)).inc()
            raise
        if isinstance(result, InputRequiredToolResult):
            outcome = "asked"
        elif result.is_error:
            outcome = "error"
        else:
            outcome = "ok"
        _outcomes.labels(operation=name, outcome=outcome).inc()
        return result
