from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import Offset
from unique_workspace_mcp.mcp.inputs.paths import PageLimit
from unique_workspace_mcp.mcp.inputs.paths import Target
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Find Files by Name",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def find(
    *,
    name: Annotated[
        str,
        Field(
            min_length=1,
            max_length=100,
            description="Words or parts of words from the file's name, such as `annual 2025`. All "
            "must be in it, in any order and either case.",
        ),
    ],
    path: Target = "/",
    offset: Offset = 0,
    limit: PageLimit = 50,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Matches:
    """Find files by words of their name, in a folder and everything below it.

    It looks at names only and finds no folders. Use search for what the files say, and tree for
    folders.
    """
    with told_to_the_client():
        return await contexts.find_files(upstream, name, target=path, offset=offset, limit=limit)
