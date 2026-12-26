from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import NewPath
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Write a Text File",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False),
)
async def write_file(
    *,
    path: NewPath,
    text: Annotated[
        str, Field(min_length=1, max_length=1_000_000, description="The file's whole new content.")
    ],
    overwrite: Annotated[
        bool, Field(description="Whether to replace a file that is already at the path.")
    ] = False,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Entry:
    """Write a text file, such as Markdown, CSV or JSON, into an existing folder.

    It writes the whole file: to change one, read it first, then write it back with overwrite. For
    a file that already exists somewhere, or is not text, use upload_file instead.
    """
    content = text.encode()
    with told_to_the_client():
        return await contexts.store_file(
            upstream,
            path,
            contexts.in_one_piece(content),
            byte_size=len(content),
            mime_type=None,
            overwrite=overwrite,
        )
