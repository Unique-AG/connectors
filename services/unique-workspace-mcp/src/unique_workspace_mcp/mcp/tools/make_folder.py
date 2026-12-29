from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import NewPath
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Create a Folder",
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
)
async def mkdir(
    *,
    path: NewPath,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Entry:
    """Create a folder and any missing folder above it, like `mkdir -p`. An existing one is returned
    as it is. A new folder gets the access rights of the folder it is in.
    """
    with told_to_the_client():
        return await contexts.make_folder(upstream, path)
