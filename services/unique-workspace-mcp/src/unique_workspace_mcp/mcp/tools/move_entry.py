from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import Destination
from unique_workspace_mcp.mcp.inputs.paths import Target
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Move or Rename",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False),
)
async def move(
    *,
    source: Target,
    destination: Destination,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Entry:
    """Move or rename a file or folder, like `mv`. It keeps its id, and nothing is ever replaced.

    Moving can change who has access, since access comes with the folder. Unique cannot move a
    folder to the root.
    """
    with told_to_the_client():
        return await contexts.move_entry(upstream, source, destination)
