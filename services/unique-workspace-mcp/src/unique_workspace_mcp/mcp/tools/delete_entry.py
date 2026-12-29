from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import Target
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Delete a File or Folder",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False),
)
async def delete(
    *,
    path: Target,
    recursive: Annotated[
        bool, Field(description="Whether to delete a folder with everything in it.")
    ] = False,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Deletion:
    """Delete a file, or a folder. These tools cannot bring it back.

    Only delete what the user asked for by name. Before a recursive delete, show the user what the
    folder holds and ask them to confirm.
    """
    with told_to_the_client():
        return await contexts.delete_entry(upstream, path, recursive=recursive)
