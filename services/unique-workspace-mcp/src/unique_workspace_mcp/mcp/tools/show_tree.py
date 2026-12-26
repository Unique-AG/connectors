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
    title="Show a Folder Tree",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def tree(
    *,
    path: Target = "/",
    depth: Annotated[int, Field(ge=1, le=6, description="How many levels to open.")] = 2,
    max_entries: Annotated[
        int, Field(ge=1, le=1000, description="How many files and folders to show at most.")
    ] = 300,
    include_files: Annotated[
        bool, Field(description="Whether to show files too, not only folders.")
    ] = True,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Tree:
    """Draw a folder of the knowledge base and what is below it, like `tree`.

    Use it to get an overview. On a large knowledge base, leave the files out or start at a
    folder. A large tree is cut at the deepest level first, and says so.
    """
    with told_to_the_client():
        return await contexts.show_tree(
            upstream, path, depth=depth, max_entries=max_entries, include_files=include_files
        )
