from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="List Scheduled Tasks",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def list_scheduled_tasks(
    *, upstream: Upstream = Depends(get_upstream)
) -> list[contexts.ScheduledTask]:
    """List the user's scheduled tasks in Unique: prompts a space gets at set times.

    It shows the paused ones too, and what keeps a task from running.
    """
    with told_to_the_client():
        return await contexts.list_scheduled_tasks(upstream)
