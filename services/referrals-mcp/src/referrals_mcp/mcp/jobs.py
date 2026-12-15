from typing import override

from fastmcp.apps.config import UI_EXTENSION_ID
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.middleware import CallNext
from fastmcp.server.middleware import Middleware
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools import ToolResult
import mcp_types

from referrals_mcp import contexts

_SHOWS_APPS = "shows_apps"


async def start_job(
    jobs: contexts.Jobs, request: contexts.JobRequest, ctx: Context
) -> contexts.JobStatus:
    """Starts the job a tool asks for. A client that runs the tool as an MCP task gets the
    finished result; any other client gets a job id to poll with get_job.
    """
    maps = await _remembered_shows_apps(ctx) if ctx.is_background_task else shows_apps(ctx)
    try:
        return await jobs.start(request, to_end=ctx.is_background_task, maps=maps)
    except contexts.JobFailedError as error:
        # `from None`: the space caused it, and the job has logged a failure.
        raise ToolError(str(error)) from None


async def get_job(jobs: contexts.Jobs, job_id: str, ctx: Context) -> contexts.JobStatus:
    try:
        return await jobs.get(job_id, maps=shows_apps(ctx))
    except (contexts.JobFailedError, contexts.UnknownJobError) as error:
        raise ToolError(str(error)) from None


def shows_apps(ctx: Context) -> bool:
    """Whether the client declared MCP Apps, so it can show show_network's map."""
    return ctx.client_supports_extension(UI_EXTENSION_ID)


async def _remembered_shows_apps(ctx: Context) -> bool:
    return await ctx.get_state(_SHOWS_APPS) is True


class RememberShowsApps(Middleware):
    """Keeps `shows_apps` in the call's state for a tool run as an MCP task: the task's context
    has no session, so it cannot read the client's extensions itself.
    """

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mcp_types.CallToolRequestParams],
        call_next: CallNext[mcp_types.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        ctx = context.fastmcp_context
        if ctx is not None and not ctx.is_background_task:
            await ctx.set_state(_SHOWS_APPS, shows_apps(ctx))
        return await call_next(context)
