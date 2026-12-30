from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.schedules import TaskId
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Delete a Scheduled Task",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False),
)
async def delete_scheduled_task(
    *, task_id: TaskId, upstream: Upstream = Depends(get_upstream)
) -> str:
    """Delete a scheduled task for good. Ask the user before, naming the task.

    To stop it for a while, pause it with update_scheduled_task instead.
    """
    with told_to_the_client():
        await contexts.delete_scheduled_task(upstream, task_id)
    return f"Deleted {task_id}."
