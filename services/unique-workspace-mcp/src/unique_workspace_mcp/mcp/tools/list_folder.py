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
    title="List a Folder",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def ls(
    *,
    path: Target = "/",
    offset: Offset = 0,
    limit: PageLimit = 100,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Listing:
    """List what is directly in a folder of Unique's knowledge base, folders first, like `ls -l`.

    Start here, or with tree, when you do not know where something is. The root `/` holds only
    folders. You see what the signed-in user may see.
    """
    with told_to_the_client():
        return await contexts.list_folder(upstream, path, offset=offset, limit=limit)
