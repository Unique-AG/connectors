from datetime import timedelta

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import Destination
from unique_workspace_mcp.mcp.inputs.paths import Target
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Copy a File or Folder",
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, open_world_hint=False
    ),
    task=TaskConfig(mode="optional", poll_interval=timedelta(seconds=3)),
)
async def copy(
    *,
    source: Target,
    destination: Destination,
    upstream: Upstream = Depends(get_upstream),
    ctx: Context = CurrentContext(),
) -> contexts.Copied:
    """Copy a file, or a folder with everything in it, like `cp -r`. Nothing is ever replaced.

    Each copy is a new file that Unique makes searchable again. A folder may hold at most 200
    files and folders in all, and at most 100 of either directly in one folder. Check
    `failed`: a copied folder can miss single files.
    """

    async def on_progress(done: int, total: int) -> None:
        await ctx.report_progress(done, total, f"Copied {done} of {total} files")

    with told_to_the_client():
        return await contexts.copy_entry(upstream, source, destination, on_progress=on_progress)
