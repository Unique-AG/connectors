from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_links
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.dependencies import get_user
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.paths import NewPath
from unique_workspace_mcp.mcp.responses.transfers import TransferLink
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Upload a File",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False),
)
async def upload_file(
    *,
    path: NewPath,
    mime_type: Annotated[
        str | None,
        Field(
            pattern=r"^[\w.+-]+/[\w.+-]+$",
            description="The file's type, e.g. `application/pdf`. Left out, it follows from the "
            "name in the path.",
        ),
    ] = None,
    overwrite: Annotated[
        bool, Field(description="Whether to replace a file that is already at the path.")
    ] = False,
    upstream: Upstream = Depends(get_upstream),
    user: UniqueUser = Depends(get_user),
    links: contexts.Links = Depends(get_links),
) -> TransferLink:
    """Get a link to upload a file of any type or size to a path in the knowledge base.

    With a shell, send the file with the returned command. Without one, give the user the link:
    it opens a page where they pick the file. The bytes never pass through this conversation. The
    link works for this one path, as the signed-in user, until it expires, so show it to nobody
    else. Afterwards, stat shows whether the file arrived and is searchable.
    """
    with told_to_the_client():
        # Now, rather than once the bytes are on their way.
        place = await contexts.check_place(upstream, path, overwrite=overwrite)
    link = links.issue(
        contexts.UploadTicket(
            user=user,
            path=path,
            folder_id=place.folder.scope_id,
            mime_type=mime_type,
            replaces=place.replaces,
        )
    )
    return TransferLink(
        url=link.url,
        expires_at=link.expires_at,
        command=f"curl --fail-with-body --upload-file 'LOCAL_FILE' '{link.url}'",
        max_bytes=links.max_upload_bytes,
    )
