import asyncio

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_spaces
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.dependencies import get_user
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.responses.who_am_i import SpaceTool
from unique_workspace_mcp.mcp.responses.who_am_i import WhoAmI
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError


@tool(
    title="Show Who and Where I Am in Unique",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def whoami(
    *,
    upstream: Upstream = Depends(get_upstream),
    user: UniqueUser = Depends(get_user),
    directory: contexts.SpaceDirectory = Depends(get_spaces),
) -> WhoAmI:
    """Show who is signed in, their home folder, the top folders and their spaces.

    Call it once at the start of any work in Unique. What only the user should see belongs in their
    home folder; "my files" and "my folder" mean it too.
    """
    with told_to_the_client():
        around, spaces, memory = await asyncio.gather(
            contexts.look_around(upstream),
            directory.spaces(upstream, user),
            _memory(upstream),
        )
        offered = await directory.offered(upstream, user)
    return WhoAmI(
        name=around.name,
        email=around.email,
        home_folder=around.home_folder,
        top_folders=around.top_folders,
        more_top_folders=around.more_top_folders,
        spaces=[SpaceTool(name=space.name, tool=space.tool_name) for space in offered],
        more_spaces=len(spaces) - len(offered),
        memory=memory,
    )


async def _memory(upstream: Upstream) -> contexts.MemorySwitch:
    try:
        return await contexts.memory_switch(upstream)
    except UpstreamError:
        return contexts.MemorySwitch.UNAVAILABLE
