from http import HTTPStatus

from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.errors import MissingPathError
from unique_workspace_mcp.contexts.files.knowledge_base import directly_in
from unique_workspace_mcp.contexts.files.knowledge_base import named
from unique_workspace_mcp.contexts.files.knowledge_base import path_of
from unique_workspace_mcp.contexts.files.knowledge_base import search_files
from unique_workspace_mcp.contexts.files.models import Folder
from unique_workspace_mcp.contexts.files.models import join
from unique_workspace_mcp.contexts.files.models import ROOT
from unique_workspace_mcp.contexts.files.models import shown_name
from unique_workspace_mcp.contexts.files.models import StoredFile
from unique_workspace_mcp.upstream import ContentInfo
from unique_workspace_mcp.upstream import ContentLookup
from unique_workspace_mcp.upstream import FolderInfo
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError

FOLDER_ID_PREFIX = "scope_"
FILE_ID_PREFIX = "cont_"
ID_PREFIXES = (FOLDER_ID_PREFIX, FILE_ID_PREFIX)
_FOLDER = TypeAdapter(FolderInfo)
_LOOKUP = TypeAdapter(ContentLookup)


async def locate(upstream: Upstream, target: str) -> Folder | StoredFile:
    """The file or folder at `target`, a path from the root or a Unique id."""
    if _is_id(target, FOLDER_ID_PREFIX):
        return await _folder_by_id(upstream, target)
    if _is_id(target, FILE_ID_PREFIX):
        return await _file_by_id(upstream, target)
    path = normalized(target)
    folder = await folder_at(upstream, path)
    if folder is not None:
        return folder
    parent_path, name = split(path)
    parent = await folder_at(upstream, parent_path)
    file = None if parent is None else await file_named(upstream, parent, name)
    if file is None:
        raise MissingPathError(f"There is no file or folder at {path}, or you have no access.")
    return file


async def locate_folder(upstream: Upstream, target: str) -> Folder:
    found = await locate(upstream, target)
    if isinstance(found, StoredFile):
        raise FileSystemError(f"{found.path} is a file, not a folder.")
    return found


async def locate_file(upstream: Upstream, target: str) -> StoredFile:
    found = await locate(upstream, target)
    if isinstance(found, Folder):
        raise FileSystemError(f"{found.path} is a folder, not a file.")
    return found


async def folder_at(upstream: Upstream, path: str) -> Folder | None:
    if path == "/":
        return ROOT
    try:
        info = await upstream.request("GET", "/folder/info", _FOLDER, params={"folderPath": path})
    except UpstreamError as error:
        if error.status_code == HTTPStatus.NOT_FOUND:
            return None
        raise
    # Under a user's home folder, Unique can answer a missing path with the folder above it.
    if await path_of(upstream, info.id) != path:
        return None
    return Folder(id=info.id, name=info.name, path=path, parent_id=info.parent_id)


async def file_named(upstream: Upstream, folder: Folder, name: str) -> StoredFile | None:
    shown = [
        info for info in await files_called(upstream, folder, name) if shown_name(info) == name
    ]
    if len(shown) > 1:
        ids = ", ".join(info.id for info in shown)
        raise FileSystemError(
            f"{len(shown)} files are called {join(folder.path, name)}. Use one of their ids "
            f"instead: {ids}"
        )
    return StoredFile(folder=folder, info=shown[0]) if shown else None


async def files_called(upstream: Upstream, folder: Folder, name: str) -> list[ContentInfo]:
    """The folder's files with `name` as their title or as their key.

    The title is the name people see. The key is what Unique matches an upload by, and a rename
    leaves it as it was, so the two can belong to different files.
    """
    if folder.id is None:
        return []
    page = await search_files(upstream, {"and": [directly_in(folder.id), named(name)]})
    return page.content_infos


def normalized(path: str) -> str:
    segments = [segment for segment in path.strip().split("/") if segment]
    if any(segment in {".", ".."} for segment in segments):
        raise FileSystemError("Give a path from the root, without `.` or `..`.")
    return "/" + "/".join(segments)


def split(path: str) -> tuple[str, str]:
    parent, _, name = path.rpartition("/")
    return parent or "/", name


def _is_id(target: str, prefix: str) -> bool:
    return target.startswith(prefix) and target.removeprefix(prefix).isalnum()


async def _folder_by_id(upstream: Upstream, folder_id: str) -> Folder:
    try:
        path = await path_of(upstream, folder_id)
    except UpstreamError as error:
        if error.status_code == HTTPStatus.NOT_FOUND:
            raise MissingPathError(f"There is no folder {folder_id}.") from None
        raise
    return Folder(id=folder_id, name=split(path)[1], path=path)


async def _file_by_id(upstream: Upstream, content_id: str) -> StoredFile:
    missing = MissingPathError(f"There is no file {content_id} in the knowledge base.")
    try:
        found = await upstream.request(
            "POST", "/content/info", _LOOKUP, json={"contentId": content_id}
        )
    except UpstreamError as error:
        if error.status_code == HTTPStatus.NOT_FOUND:
            raise missing from None
        raise
    if not found.content_info:
        raise missing
    info = found.content_info[0]
    # A file of a chat belongs to the chat, not to a folder.
    if info.owner_id is None or not info.owner_id.startswith(FOLDER_ID_PREFIX):
        raise missing
    return StoredFile(folder=await _folder_by_id(upstream, info.owner_id), info=info)
