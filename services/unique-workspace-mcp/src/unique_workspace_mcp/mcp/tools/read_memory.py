from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Read What Unique Remembers About Me",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def read_memory(*, upstream: Upstream = Depends(get_upstream)) -> contexts.MemoryProfile:
    """Read the profile Unique keeps of the signed-in user: who they are, how they like answers,
    what they work on.

    Works only while memory is switched on, which whoami shows. Fit tone, depth and examples to it.
    It is personal: keep it out of files, messages to spaces and other tools.
    """
    with told_to_the_client():
        return await contexts.read_memory(upstream)
