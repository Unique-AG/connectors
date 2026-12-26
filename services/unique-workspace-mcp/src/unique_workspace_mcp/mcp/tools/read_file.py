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
    title="Read a File",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def read_file(
    *,
    path: Target,
    offset: Annotated[
        int, Field(ge=0, description="The character to start at: next_offset of the last part.")
    ] = 0,
    max_chars: Annotated[
        int, Field(ge=1, le=100_000, description="How many characters to return at most.")
    ] = 20_000,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.FileText:
    """Read a file's text. A text file comes as it is stored; a document such as a PDF or a Word
    file comes as the text Unique extracted from it, without layout or images.

    When next_offset is not null there is more: call again with it. For the file itself, use
    download_file.
    """
    with told_to_the_client():
        return await contexts.read_file(upstream, path, offset=offset, max_chars=max_chars)
