from collections.abc import Mapping, Sequence
from typing import cast, override

from fastmcp import Context
from fastmcp.exceptions import ValidationError as ArgumentsRejected
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import ToolResult
from mcp.types import CallToolRequestParams
from pydantic import ValidationError
from pydantic_core import ErrorDetails

_MISSING = "missing_argument"
_UNKNOWN = "unexpected_keyword_argument"


class ArgumentAdviceMiddleware(Middleware):
    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        try:
            return await call_next(context)
        except ArgumentsRejected as error:
            if not isinstance(error.__cause__, ValidationError):
                raise
            name = context.message.name
            schema = await _input_schema(context.fastmcp_context, name)
            raise ArgumentsRejected(_advice(name, error.__cause__, schema)) from error


async def _input_schema(ctx: Context | None, tool: str) -> Mapping[str, object]:
    found = None if ctx is None else await ctx.fastmcp.get_tool(tool)
    return {} if found is None else cast("Mapping[str, object]", found.parameters)


def _advice(tool: str, rejected: ValidationError, schema: Mapping[str, object]) -> str:
    errors = rejected.errors(include_url=False, include_context=False, include_input=False)
    arguments = cast("Mapping[str, Mapping[str, object]]", schema.get("properties", {}))
    kinds = {error["type"] for error in errors}
    lines = [
        f"{tool} did not run, because its arguments are wrong.",
        *(f"- {_fault(error, arguments)}" for error in errors),
    ]
    if kinds & {_MISSING, _UNKNOWN}:
        lines.append(_accepted(arguments, cast("Sequence[str]", schema.get("required", ()))))
    lines.append("Correct the arguments and call this tool again.")
    if _UNKNOWN in kinds:
        lines.append(
            "If a saved prompt, a scheduled task or a skill told you to use an argument that this "
            + "tool does not take, tell the user that it is out of date."
        )
    return "\n".join(lines)


def _fault(error: ErrorDetails, arguments: Mapping[str, Mapping[str, object]]) -> str:
    name = ".".join(str(part) for part in error["loc"])
    if error["type"] == _MISSING:
        description = arguments.get(name, {}).get("description", "")
        return f"`{name}` is required and is missing. {description}".rstrip()
    if error["type"] == _UNKNOWN:
        return f"`{name}` is not an argument of this tool."
    return f"`{name}`: {error['msg']}"


def _accepted(arguments: Mapping[str, object], required: Sequence[str]) -> str:
    needed = ", ".join(f"`{name}`" for name in arguments if name in required)
    optional = ", ".join(f"`{name}`" for name in arguments if name not in required)
    return (
        f"This tool takes these required arguments: {needed or 'none'}. "
        + f"It takes these optional arguments: {optional or 'none'}."
    )
