"""Every space of the signed-in user as a tool of its own, over the one `ask_space` tool.

Which spaces there are differs by user and changes while the server runs, but a background task
can only run a tool the server had when it started. So a space's tool is only a name and a
description: a call to it becomes a call to `ask_space` before anything else sees it.
"""

from collections.abc import Sequence
import logging
from typing import cast, override

from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.middleware import CallNext
from fastmcp.server.middleware import Middleware
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools import Tool
from fastmcp.tools import ToolResult
import mcp_types as mt

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_spaces
from unique_workspace_mcp.mcp.dependencies import get_user
from unique_workspace_mcp.mcp.dependencies import upstream_of

_LOGGER = logging.getLogger(__name__)
_ASK_SPACE = "ask_space"


class SpaceToolsMiddleware(Middleware):
    """Goes before the metrics middleware, which would otherwise count every space of every
    company under a name of its own. `SpaceLookupMiddleware` finds the space.
    """

    @override
    async def on_list_tools(
        self,
        context: MiddlewareContext[mt.ListToolsRequest],
        call_next: CallNext[mt.ListToolsRequest, Sequence[Tool]],
    ) -> Sequence[Tool]:
        tools = await call_next(context)
        ask_space = next((tool for tool in tools if tool.name == _ASK_SPACE), None)
        if ask_space is None:
            return tools
        ctx = _fastmcp_context(context)
        try:
            user = get_user()
            spaces = await get_spaces(ctx).offered(upstream_of(ctx, user), user)
        except ToolError:
            # No user, or Unique failed. list_spaces tells the client which.
            _LOGGER.warning("Listed the tools without the user's spaces", exc_info=True)
            return tools
        return [*tools, *(_space_tool(ask_space, space) for space in spaces)]

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        name = context.message.name
        if not name.startswith(contexts.TOOL_PREFIX) or name == _ASK_SPACE:
            return await call_next(context)
        return await call_next(_asking(context, name))


class SpaceLookupMiddleware(Middleware):
    """Puts the space's id where `SpaceToolsMiddleware` left its tool's name. Goes after the rate
    limit, since a name nobody has costs a read of the user's spaces.
    """

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        name = (context.message.arguments or {}).get("space_id")
        if (
            context.message.name != _ASK_SPACE
            or not isinstance(name, str)
            or not name.startswith(contexts.TOOL_PREFIX)
        ):
            return await call_next(context)
        ctx = _fastmcp_context(context)
        user = get_user()
        space = await get_spaces(ctx).named(upstream_of(ctx, user), user, tool_name=name)
        if space is None:
            raise ToolError(
                "This space is gone, was renamed, or is no longer shared with you. Call "
                "list_spaces for the current ones."
            )
        return await call_next(_asking(context, space.id))


def _asking(
    context: MiddlewareContext[mt.CallToolRequestParams], space_id: str
) -> MiddlewareContext[mt.CallToolRequestParams]:
    arguments = {**(context.message.arguments or {}), "space_id": space_id}
    message = context.message.model_copy(update={"name": _ASK_SPACE, "arguments": arguments})
    return context.copy(message=message)


def _fastmcp_context[T](context: MiddlewareContext[T]) -> Context:
    assert context.fastmcp_context is not None, "a request always has a context"
    return context.fastmcp_context


def _space_tool(ask_space: Tool, space: contexts.Space) -> Tool:
    parameters = cast(dict[str, object], ask_space.parameters)
    properties = cast(dict[str, object], parameters["properties"])
    required = cast(list[str], parameters.get("required", []))
    about = (
        f"Its owner describes it as: {space.description}"
        if space.description
        else "Its owner gave no description."
    )
    return ask_space.model_copy(
        update={
            "name": space.tool_name,
            "title": f"Ask {space.name}",
            "description": (
                f"Ask the Unique space “{space.name}” as a subagent. {about}\n\n"
                "It works on the message with its own tools and knowledge, as the signed-in user, "
                "and can take minutes. When status is `running`, call get_space_answer with the "
                "chat_id and message_id until it is `done`."
            ),
            "parameters": {
                **parameters,
                "properties": {
                    key: value for key, value in properties.items() if key != "space_id"
                },
                "required": [key for key in required if key != "space_id"],
            },
        }
    )
