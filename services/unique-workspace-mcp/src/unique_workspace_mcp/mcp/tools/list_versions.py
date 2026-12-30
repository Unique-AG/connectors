from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import Offset
from unique_workspace_mcp.mcp.inputs.paths import PageLimit
from unique_workspace_mcp.mcp.inputs.paths import Target
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="List a File's Earlier Versions",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def list_versions(
    *,
    path: Target,
    offset: Offset = 0,
    limit: PageLimit = 20,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Versions:
    """List the earlier versions of a file, for restore_version.

    Files replaced with these tools have them. A file that was only ever replaced elsewhere may
    have none.
    """
    with told_to_the_client():
        return await contexts.list_versions(upstream, path, offset=offset, limit=limit)
