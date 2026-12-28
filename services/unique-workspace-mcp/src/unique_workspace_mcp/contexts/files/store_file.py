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
# Unique then keeps what an upload replaces, for restore_version.
_KEEP_VERSIONS = {"versioningEnabled": True}
_DEFAULT_MIME_TYPE = "application/octet-stream"


async def store_file(
    upstream: Upstream,
    path: str,
    body: AsyncIterable[bytes],
    *,
    byte_size: int,
    mime_type: str | None,
    overwrite: bool,
    folder_id: str | None = None,
    replaces: str | None = None,
) -> Entry:
    """Stores the bytes as the file at `path`, whose folder must exist. With `folder_id` and
    `replaces`, only in that folder and over that file.
    """
    place = await check_place(upstream, path, overwrite=overwrite)
    if folder_id is not None and place.folder.id != folder_id:
        raise FileSystemError(
            f"{place.folder.path} is no longer the folder this file was meant for. Look at it, "
            "then start again."
        )
    if replaces is not None and place.replaces != replaces:
        raise FileSystemError(
            f"The file this link replaces is no longer at {normalized(path)}. Ask for a new link."
        )
    kind = mime_type or guessed_type(place.name)
    details = {"key": place.key, "title": place.name, "mimeType": kind}
    target = await _upsert(
        upstream, {"input": details, "scopeId": place.folder.scope_id, **_KEEP_VERSIONS}
    )
    # Unique picks the file by its key alone, so another can have taken the key since the check.
    if (
        target.id != place.replaces
        if place.replaces is not None
        else await _is_finished(upstream, target.id)
    ):
        raise _replaced_meanwhile(path)
    try:
        if target.write_url is None or target.read_url is None:
            raise UpstreamError("Unique gave no place to upload the file to.")
        await upstream.store_file(target.write_url, body, mime_type=kind, byte_size=byte_size)
        # The second call tells Unique the bytes are there, and starts making them searchable.
        try:
            finished = await _upsert(
                upstream,
                {
                    "input": {**details, "byteSize": byte_size},
                    "scopeId": place.folder.scope_id,
                    "fileUrl": target.read_url,
                    **_KEEP_VERSIONS,
                },
            )
        except UpstreamError as error:
            if place.replaces is None:
                raise
            raise FileSystemError(
                f"The new content of {normalized(path)} was sent, but Unique did not confirm it. "
                "The old content may be gone. Upload the file again."
            ) from error
        if finished.id != target.id:
            raise _replaced_meanwhile(path)
    except BaseException:
        if place.replaces is None:
            await _discard(upstream, target.id)
        raise
    if place.replaces is None and await _is_gone(upstream, target.id):
        raise FileSystemError(
            f"{normalized(path)} was removed right after the upload, maybe because another upload "
            "of the same name failed. Upload it again."
        )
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
    """Removes the empty file a failed upload leaves, without hiding why the upload failed. A
    finished one is another upload's.
    """
    try:
        if await _is_finished(upstream, content_id):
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


async def _is_gone(upstream: Upstream, content_id: str) -> bool:
    """Two uploads of one new name share the file, so the cleanup of a failed one can remove it
    while the other finishes.
    """
    try:
        _ = await locate_file(upstream, content_id)
    except MissingPathError:
        return True
    except UpstreamError:
        _LOGGER.warning(
            "Could not check on an uploaded file", extra={"content_id": content_id}, exc_info=True
        )
    return False


async def _is_finished(upstream: Upstream, content_id: str) -> bool:
    """Whether an upload completed the file. Until then it has no size and stays queued, while a
    finished empty file moves on.
    """
    info = (await locate_file(upstream, content_id)).info
    return bool(info.byte_size) or info.ingestion_state not in {None, "QUEUED"}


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
