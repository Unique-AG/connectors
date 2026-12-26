from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.errors import MissingPathError
from unique_workspace_mcp.contexts.files.locate import file_named
from unique_workspace_mcp.contexts.files.locate import files_called
from unique_workspace_mcp.contexts.files.locate import folder_at
from unique_workspace_mcp.contexts.files.locate import ID_PREFIXES
from unique_workspace_mcp.contexts.files.locate import locate
from unique_workspace_mcp.contexts.files.locate import normalized
from unique_workspace_mcp.contexts.files.locate import split
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.contexts.files.models import Folder
from unique_workspace_mcp.contexts.files.models import join
from unique_workspace_mcp.contexts.files.models import StoredFile
from unique_workspace_mcp.upstream import ContentInfo
from unique_workspace_mcp.upstream import FolderInfo
from unique_workspace_mcp.upstream import FolderMove
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError

_FOLDER = TypeAdapter(FolderInfo)
_MOVED = TypeAdapter(FolderMove)
_CONTENT = TypeAdapter(ContentInfo)


async def move_entry(upstream: Upstream, source: str, destination: str) -> Entry:
    """Moves or renames as `mv` does: into `destination` when that is a folder, else to that
    path. Nothing is ever replaced.
    """
    moved = await locate(upstream, source)
    if isinstance(moved, Folder) and moved.id is None:
        raise FileSystemError("The root cannot be moved.")
    folder, name = await landing(upstream, moved, destination)
    path = join(folder.path, name)
    if path == moved.path:
        raise FileSystemError(f"{path} is already there.")
    if isinstance(moved, StoredFile):
        return await _move_file(upstream, moved, folder=folder, name=name)
    return await _move_folder(upstream, moved, folder=folder, name=name)


async def landing(
    upstream: Upstream, moved: Folder | StoredFile, destination: str
) -> tuple[Folder, str]:
    """The folder and the name `moved` gets, checked to be free."""
    if destination.startswith(ID_PREFIXES):
        found = await locate(upstream, destination)
        if isinstance(found, StoredFile):
            raise FileSystemError(f"{found.path} already exists.")
        folder, name = found, moved.name
    else:
        wanted = normalized(destination)
        into = await folder_at(upstream, wanted)
        if into is not None and into.path != moved.path:
            folder, name = into, moved.name
        else:
            parent_path, name = split(wanted)
            parent = await folder_at(upstream, parent_path)
            if parent is None:
                raise MissingPathError(f"There is no folder {parent_path}. Create it first.")
            folder = parent
    path = join(folder.path, name)
    if isinstance(moved, Folder) and f"{path}/".startswith(f"{moved.path}/") and path != moved.path:
        raise FileSystemError(f"{moved.path} cannot go into itself.")
    if path != moved.path and (
        await folder_at(upstream, path) is not None
        or await file_named(upstream, folder, name) is not None
    ):
        raise FileSystemError(f"{path} already exists.")
    return folder, name


async def _move_file(upstream: Upstream, file: StoredFile, *, folder: Folder, name: str) -> Entry:
    if folder.id is None:
        raise FileSystemError("Files cannot be stored at the root. Name a folder in the path.")
    changes: dict[str, str] = {}
    if name != file.name:
        changes["title"] = name
    if folder.id != file.folder.id:
        changes["ownerId"] = folder.id
        # Two files of a folder with one key would answer the same upload.
        clash = [
            info
            for info in await files_called(upstream, folder, file.info.key)
            if info.key == file.info.key
        ]
        if clash:
            raise FileSystemError(
                f"{folder.path} holds a file first uploaded under the same name "
                f"({clash[0].id}). Copy the file instead of moving it."
            )
    _ = await upstream.request("PATCH", f"/content/{file.id}", _CONTENT, json=changes)
    return Entry(
        kind="file",
        id=file.id,
        name=name,
        path=join(folder.path, name),
        size_bytes=file.info.byte_size,
        mime_type=file.info.mime_type,
        ingestion_state=file.info.ingestion_state,
    )


async def _move_folder(upstream: Upstream, moved: Folder, *, folder: Folder, name: str) -> Entry:
    relocated = folder.path != split(moved.path)[0]
    if relocated:
        if folder.id is None:
            raise FileSystemError("Unique cannot move a folder to the root.")
        _ = await upstream.request(
            "POST", f"/folder/{moved.scope_id}/move", _MOVED, json={"newParentId": folder.id}
        )
    if name != moved.name:
        try:
            _ = await upstream.request(
                "PATCH", f"/folder/{moved.scope_id}", _FOLDER, json={"name": name}
            )
        except UpstreamError as error:
            if not relocated:
                raise
            raise FileSystemError(
                f"{moved.path} was moved to {join(folder.path, moved.name)}, but could not be "
                f"renamed to {name}. Rename it there, by its id {moved.scope_id}."
            ) from error
    return Entry(kind="folder", id=moved.scope_id, name=name, path=join(folder.path, name))
