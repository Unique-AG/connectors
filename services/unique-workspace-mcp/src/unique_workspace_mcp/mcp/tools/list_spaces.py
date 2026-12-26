from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_spaces
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.dependencies import get_user
from unique_workspace_mcp.mcp.inputs.paths import Offset
from unique_workspace_mcp.mcp.inputs.paths import PageLimit
from unique_workspace_mcp.mcp.responses.spaces import ListedSpace
from unique_workspace_mcp.mcp.responses.spaces import SpaceList
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="List Unique Spaces",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def list_spaces(
    *,
    query: Annotated[
        str | None,
        Field(max_length=200, description="Only spaces whose name or description contains this."),
    ] = None,
    offset: Offset = 0,
    limit: PageLimit = 50,
    upstream: Upstream = Depends(get_upstream),
    user: UniqueUser = Depends(get_user),
    directory: contexts.SpaceDirectory = Depends(get_spaces),
) -> SpaceList:
    """List the Unique spaces the signed-in user can open, with what each is for.

    Many of them are tools of their own already, named in `tool`. Use this to find the others, and
    ask them with ask_space.
    """
    wanted = (query or "").casefold()
    spaces = [
        space
        for space in await directory.spaces(upstream, user)
        if wanted in space.name.casefold() or wanted in space.description.casefold()
    ]
    tools = {space.id for space in await directory.offered(upstream, user)}
    end = min(offset + limit, len(spaces))
    return SpaceList(
        spaces=[
            ListedSpace(
                id=space.id,
                name=space.name,
                description=space.description,
                tool=space.tool_name if space.id in tools else None,
            )
            for space in spaces[offset:end]
        ],
        next_offset=end if end < len(spaces) else None,
    )
