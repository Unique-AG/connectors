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
    title="Restore an Earlier Version",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False),
)
async def restore_version(
    *,
    path: Target,
    version_id: Annotated[
        str,
        Field(pattern=r"^[A-Za-z0-9_-]+$", description="The version_id from list_versions."),
    ],
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Entry:
    """Make an earlier version of a file its content again. Ask the user before.

    The current content becomes a version itself. The file keeps its name, but goes back to the
    folder it was in at the time, which can change who sees it: compare the version's folder first.
    """
    with told_to_the_client():
        return await contexts.restore_version(upstream, path, version_id)
