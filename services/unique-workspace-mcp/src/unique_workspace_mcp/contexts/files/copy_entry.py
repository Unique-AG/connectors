from collections.abc import Awaitable, Callable

from pydantic import BaseModel
from pydantic import Field

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.knowledge_base import files_in
from unique_workspace_mcp.contexts.files.knowledge_base import folders_in
from unique_workspace_mcp.contexts.files.locate import locate
from unique_workspace_mcp.contexts.files.locate import split
from unique_workspace_mcp.contexts.files.make_folder import make_folder_in
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.contexts.files.models import Folder
from unique_workspace_mcp.contexts.files.models import join
from unique_workspace_mcp.contexts.files.models import StoredFile
from unique_workspace_mcp.contexts.files.move_entry import landing
from unique_workspace_mcp.contexts.files.store_file import store_file
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError

MOST_COPIED = 200


async def copy_entry(
    upstream: Upstream,
    source: str,
    destination: str,
    *,
    on_progress: Callable[[int, int], Awaitable[None]],
) -> Copied:
    """Copies as `cp -r` does. Unique has no copy of its own, so every file is read and stored
    again, as a new file with an id of its own.
    """
    copied = await locate(upstream, source)
    folder, name = await landing(upstream, copied, destination)
    path = join(folder.path, name)
    if path == copied.path:
        raise FileSystemError(f"{path} is already there. Give the copy another name.")
    if isinstance(copied, StoredFile):
        return Copied(
            entry=await _copy_file(upstream, copied, folder=folder, name=name), files=1, failed=[]
        )
    if copied.id is None:
        raise FileSystemError("The root cannot be copied.")
    # Read in full first, so a folder that is too large is refused before anything is written.
    plan = await _plan(upstream, copied)
    created = await make_folder_in(upstream, folder, name)
    # The new folder for each copied one, by the path of the copied one.
    copies = {copied.path: created}
    for below in plan.folders:
        parent = copies[split(below.path)[0]]
        copies[below.path] = await make_folder_in(upstream, parent, below.name)
    failed: list[str] = []
    for done, file in enumerate(plan.files, start=1):
        try:
            _ = await _copy_file(upstream, file, folder=copies[file.folder.path], name=file.name)
        except (FileSystemError, UpstreamError) as error:
            failed.append(f"{file.path}: {error}")
        await on_progress(done, len(plan.files))
    return Copied(
        entry=Entry(kind="folder", id=created.scope_id, name=created.name, path=created.path),
        files=len(plan.files) - len(failed),
        failed=failed,
    )


async def _copy_file(upstream: Upstream, file: StoredFile, *, folder: Folder, name: str) -> Entry:
    async with upstream.open_file(file.id) as response:
        length = response.headers.get("Content-Length")
        byte_size = int(length) if length is not None else file.info.byte_size
        if byte_size is None:
            raise FileSystemError(f"Unique does not say how large {file.path} is.")
        return await store_file(
            upstream,
            join(folder.path, name),
            response.aiter_bytes(),
            byte_size=byte_size,
            mime_type=file.info.mime_type,
            overwrite=False,
            folder_id=folder.id,
        )


async def _plan(upstream: Upstream, root: Folder) -> _Plan:
    plan = _Plan(folders=[], files=[])
    waiting = [root]
    while waiting:
        folder = waiting.pop()
        folders = await folders_in(upstream, folder.id)
        files = await files_in(upstream, folder.id)
        plan.folders += [
            Folder(id=info.id, name=info.name, path=join(folder.path, info.name))
            for info in folders.folder_infos
        ]
        plan.files += [StoredFile(folder=folder, info=info) for info in files.content_infos]
        waiting += plan.folders[len(plan.folders) - len(folders.folder_infos) :]
        cut = folders.total_count > len(folders.folder_infos)
        if (
            cut
            or len(plan.files) + len(plan.folders) > MOST_COPIED
            or files.total_count > len(files.content_infos)
        ):
            raise FileSystemError(
                f"{root.path} holds more than {MOST_COPIED} files and folders, or more than 100 in "
                "one folder. Copy its folders one by one."
            )
    return plan


class _Plan(BaseModel):
    folders: list[Folder]
    files: list[StoredFile]


class Copied(BaseModel):
    """What was copied, and what was not."""

    entry: Entry = Field(description="The new file or folder.")
    files: int = Field(description="How many files were copied.")
    failed: list[str] = Field(
        description="Each file that was not copied, with the reason. Empty when all were."
    )
