from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.locate import folder_at
from unique_workspace_mcp.contexts.files.locate import normalized
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.contexts.files.models import Folder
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


def _entry(folder: Folder) -> Entry:
    return Entry(kind="folder", id=folder.id or "", name=folder.name, path=folder.path)
