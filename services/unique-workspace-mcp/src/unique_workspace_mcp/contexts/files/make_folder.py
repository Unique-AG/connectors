from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.locate import folder_at
from unique_workspace_mcp.contexts.files.locate import normalized
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.contexts.files.models import Folder
from unique_workspace_mcp.contexts.files.models import join
from unique_workspace_mcp.upstream import CreatedFolders
from unique_workspace_mcp.upstream import Upstream

_CREATED = TypeAdapter(CreatedFolders)


async def make_folder(upstream: Upstream, path: str) -> Entry:
    """The folder at `path`, created with the folders above it when it is not there yet."""
    wanted = normalized(path)
    folder = await folder_at(upstream, wanted)
    if folder is None:
        _ = await upstream.request(
            "POST", "/folder", _CREATED, json={"paths": [wanted], "inheritAccess": True}
        )
        # Not the id Unique answers, which can be another folder's under a user's home folder.
        folder = await folder_at(upstream, wanted)
        if folder is None:
            raise FileSystemError(f"Unique did not create {wanted}.")
    return _entry(folder)


async def make_folder_in(upstream: Upstream, parent: Folder, name: str) -> Folder:
    """The folder `name` in exactly `parent`, not in another folder that took its path."""
    path = join(parent.path, name)
    place: dict[str, object] = (
        {"paths": [path]}
        if parent.id is None
        else {"parentScopeId": parent.id, "relativePaths": [name]}
    )
    _ = await upstream.request("POST", "/folder", _CREATED, json={**place, "inheritAccess": True})
    folder = await folder_at(upstream, path)
    if folder is None or folder.parent_id != parent.id:
        raise FileSystemError(f"{parent.path} was moved or replaced meanwhile. Look at it again.")
    return folder


def _entry(folder: Folder) -> Entry:
    return Entry(kind="folder", id=folder.id or "", name=folder.name, path=folder.path)
