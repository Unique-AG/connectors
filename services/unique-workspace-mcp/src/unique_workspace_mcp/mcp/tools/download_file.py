from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_links
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import Target
from unique_workspace_mcp.mcp.responses.transfers import TransferLink
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Download a File",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def download_file(
    *,
    path: Target,
    upstream: Upstream = Depends(get_upstream),
    links: contexts.Links = Depends(get_links),
) -> TransferLink:
    """Get a link to download a file as it is stored, whatever its type or size.

    With a shell, fetch it with the returned command. Without one, give the user the link. The
    link works once, for this one file, as the signed-in user, and expires within minutes. Give it
    to nobody but the user, and put it in no other tool, file or message. To read a
    file's text here, use read_file.
    """
    with told_to_the_client():
        file = await contexts.locate_file(upstream, path)
    link = await links.issue(contexts.DownloadTicket(user=upstream.user, content_id=file.id))
    return TransferLink(
        url=link.url,
        expires_at=link.expires_at,
        command=f"curl --fail-with-body --output 'LOCAL_FILE' '{link.url}'",
        max_bytes=None,
    )
