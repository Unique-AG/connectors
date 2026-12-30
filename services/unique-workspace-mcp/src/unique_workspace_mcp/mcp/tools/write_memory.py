from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Change What Unique Remembers About Me",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False),
)
async def write_memory(
    *,
    text: Annotated[
        str,
        Field(
            min_length=1,
            max_length=100_000,
            description="The whole new profile with every section, from its first `## ` heading.",
        ),
    ],
    expected_version: Annotated[
        str, Field(description="The version from the read_memory this change is based on.")
    ],
    upstream: Upstream = Depends(get_upstream),
) -> contexts.MemoryProfile:
    """Replace the profile Unique keeps of the signed-in user.

    Only when the user asks to remember, change or forget something, and after they agreed to the
    exact change. Never store secrets, or personal data of anyone but the user. Read the skill
    `unique-memory` first.
    """
    with told_to_the_client():
        return await contexts.write_memory(upstream, text, expected_version=expected_version)
