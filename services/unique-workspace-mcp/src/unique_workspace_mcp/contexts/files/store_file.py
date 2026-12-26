from collections.abc import AsyncIterable, AsyncIterator
import logging
import mimetypes
from pathlib import PurePosixPath
import secrets

from pydantic import BaseModel
from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.errors import MissingPathError
from unique_workspace_mcp.contexts.files.locate import file_named
from unique_workspace_mcp.contexts.files.locate import files_called
from unique_workspace_mcp.contexts.files.locate import folder_at
from unique_workspace_mcp.contexts.files.locate import locate_file
from unique_workspace_mcp.contexts.files.locate import normalized
from unique_workspace_mcp.contexts.files.locate import split
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.contexts.files.models import Folder
from unique_workspace_mcp.upstream import Deleted
from unique_workspace_mcp.upstream import UploadTarget
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
_UPLOAD = TypeAdapter(UploadTarget)
_DELETED = TypeAdapter(Deleted)
_DEFAULT_MIME_TYPE = "application/octet-stream"


async def store_file(
    upstream: Upstream,
    path: str,
    body: AsyncIterable[bytes],
    *,
    byte_size: int,
    mime_type: str | None,
    overwrite: bool,
    replaces: str | None = None,
) -> Entry:
    """Stores the bytes as the file at `path`, whose folder must exist. With `replaces`, only the
    file with that id is overwritten.
    """
    place = await check_place(upstream, path, overwrite=overwrite)
    if replaces is not None and place.replaces != replaces:
        raise FileSystemError(
            f"The file this link replaces is no longer at {normalized(path)}. Ask for a new link."
        )
    kind = mime_type or guessed_type(place.name)
    details = {"key": place.key, "title": place.name, "mimeType": kind}
    target = await _upsert(upstream, {"input": details, "scopeId": place.folder.scope_id})
    # Unique picks the file by its key alone, so another can have taken the key since the check.
    if (
        target.id != place.replaces
        if place.replaces is not None
        else await _holds_bytes(upstream, target.id)
    ):
        raise _replaced_meanwhile(path)
    try:
        if target.write_url is None or target.read_url is None:
            raise UpstreamError("Unique gave no place to upload the file to.")
        await upstream.store_file(target.write_url, body, mime_type=kind, byte_size=byte_size)
        # The second call tells Unique the bytes are there, and starts making them searchable.
        finished = await _upsert(
            upstream,
            {
                "input": {**details, "byteSize": byte_size},
                "scopeId": place.folder.scope_id,
                "fileUrl": target.read_url,
            },
        )
        if finished.id != target.id:
            raise _replaced_meanwhile(path)
    except BaseException:
        if place.replaces is None:
            await _discard(upstream, target.id)
        raise
    return Entry(
        kind="file",
        id=target.id,
        name=place.name,
        path=normalized(path),
        size_bytes=byte_size,
        mime_type=kind,
    )


async def check_place(upstream: Upstream, path: str, *, overwrite: bool) -> Place:
    """Where a file at `path` would go, or why it cannot go there."""
    wanted = normalized(path)
    parent_path, name = split(wanted)
    if parent_path == "/":
        raise FileSystemError("Files cannot be stored at the root. Name a folder in the path.")
    folder = await folder_at(upstream, parent_path)
    if folder is None:
        raise MissingPathError(f"There is no folder {parent_path}. Create it first.")
    if await folder_at(upstream, wanted) is not None:
        raise FileSystemError(f"{wanted} is a folder. Add the file's name to the path.")
    existing = await file_named(upstream, folder, name)
    if existing is not None:
        if not overwrite:
            raise FileSystemError(f"{wanted} already exists. Set overwrite to replace it.")
        return Place(folder=folder, name=name, key=existing.info.key, replaces=existing.id)
    # Unique matches an upload by key, so a file renamed away from this name would be overwritten.
    taken = {info.key for info in await files_called(upstream, folder, name)}
    return Place(
        folder=folder, name=name, key=_free_key(name) if name in taken else name, replaces=None
    )


async def in_one_piece(content: bytes) -> AsyncIterator[bytes]:
    yield content


def guessed_type(name: str) -> str:
    return mimetypes.guess_type(name)[0] or _DEFAULT_MIME_TYPE


def _free_key(name: str) -> str:
    path = PurePosixPath(name)
    return f"{path.stem}-{secrets.token_hex(4)}{path.suffix}"


async def _upsert(upstream: Upstream, body: dict[str, object]) -> UploadTarget:
    return await upstream.request("POST", "/content/upsert", _UPLOAD, json=body)


async def _discard(upstream: Upstream, content_id: str) -> None:
    """Removes the empty file a failed upload leaves, without hiding why the upload failed. One that
    holds bytes was finished by another upload.
    """
    try:
        if await _holds_bytes(upstream, content_id):
            return
        _ = await upstream.request("DELETE", f"/content/{content_id}", _DELETED)
    except MissingPathError:
        return
    except UpstreamError:
        _LOGGER.warning(
            "Could not remove the empty file of a failed upload",
            extra={"content_id": content_id},
            exc_info=True,
        )


async def _holds_bytes(upstream: Upstream, content_id: str) -> bool:
    return bool((await locate_file(upstream, content_id)).info.byte_size)


def _replaced_meanwhile(path: str) -> FileSystemError:
    return FileSystemError(
        f"Another file took the place of {normalized(path)} during the upload. Look at the folder "
        "before you try again."
    )


class Place(BaseModel):
    """Where a file goes: `key` is what Unique matches the upload by, `name` what people see, and
    `replaces` the id of the file already there.
    """

    folder: Folder
    name: str
    key: str
    replaces: str | None
