from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.knowledge_base import files_in
from unique_workspace_mcp.contexts.files.knowledge_base import folders_in
from unique_workspace_mcp.contexts.files.locate import locate
from unique_workspace_mcp.contexts.files.models import StoredFile
from unique_workspace_mcp.upstream import Deleted
from unique_workspace_mcp.upstream import FolderDeletion
from unique_workspace_mcp.upstream import Upstream

_DELETED = TypeAdapter(Deleted)
_FOLDER_DELETION = TypeAdapter(FolderDeletion)


async def delete_entry(upstream: Upstream, target: str, *, recursive: bool) -> Deletion:
    """Deletes a file, or a folder with everything in it when `recursive` is set."""
    found = await locate(upstream, target)
    if isinstance(found, StoredFile):
        _ = await upstream.request("DELETE", f"/content/{found.id}", _DELETED)
        return Deletion(path=found.path, id=found.id)
    if found.id is None:
        raise FileSystemError("The root cannot be deleted.")
    if not recursive:
        folders = await folders_in(upstream, found.id, take=1)
        files = await files_in(upstream, found.id, take=1)
        held = folders.total_count + files.total_count
        if held:
            raise FileSystemError(
                f"{found.path} is not empty: it directly holds {folders.total_count} folders and "
                f"{files.total_count} files. Set recursive to delete them all with it."
            )
    result = await upstream.request(
        "DELETE", f"/folder/{found.id}", _FOLDER_DELETION, params={"recursive": recursive}
    )
    if result.failed_folders:
        reasons = "; ".join(
            f"{folder.path or folder.name or folder.id}: {folder.fail_reason or 'no reason given'}"
            for folder in result.failed_folders
        )
        raise FileSystemError(f"Not everything was deleted. {reasons}")
    return Deletion(path=found.path, id=found.id)


class Deletion(BaseModel):
    """What was deleted."""

    path: str = Field(description="The path it had.")
    id: str = Field(description="The id it had.")
