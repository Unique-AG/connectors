from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import Target
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Show File or Folder Details",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def stat(
    *,
    path: Target,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Entry:
    """Show one file's or folder's path, id, size, type and state.

    Use it to turn an id into a path, or to see whether an uploaded file is searchable yet.
    """
    with told_to_the_client():
        return await contexts.describe(upstream, path)
