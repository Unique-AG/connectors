"""Knowledge Base upload tool: save a file from the chat in a folder.

Off unless KB_MCP_ENABLED_TOOLS names it.
"""

import contextlib
import functools
import logging
import mimetypes
import re
import secrets
from collections.abc import AsyncGenerator
from pathlib import Path, PurePath
from typing import Annotated

import anyio
import anyio.to_thread
import requests
import unique_sdk
from fastmcp import Context
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult, tool
from mcp.types import InputRequiredResult, TextContent, ToolAnnotations
from mcp_elicitation import Elicitation, needs_answer
from mcp_files import (
    IDENTIFIER,
    FileInput,
    fetch_file,
    file_schema,
)
from pydantic import Field
from unique_mcp import (
    ContextRequirements,
    get_unique_settings_async,
    merge_tool_meta,
)
from unique_sdk import InvalidRequestError
from unique_sdk._error import PermissionError as UniquePermissionError
from unique_sdk.utils.file_io import (
    _apply_ingestion_upload_url_override,  # pyright: ignore[reportPrivateUsage]
)
from unique_toolkit.content.functions import search_contents_async
from unique_toolkit.content.schemas import Content, ContentChunk

from kb_mcp.common.correlation import correlation_id
from kb_mcp.common.icons import tool_icons
from kb_mcp.common.references import (
    UNEXPECTED_ERROR_MESSAGE,
    chunk_to_text_content,
    is_unique_ai_client,
)
from kb_mcp.elicitation import get_elicitation
from kb_mcp.settings import get_settings

_LOGGER = logging.getLogger(__name__)

# The file is on disk while it is copied, so it must fit the chart's /tmp (256 MiB).
_MAX_BYTES = 50_000_000
_MAX_NAME_BYTES = 255
_ACCEPT = (".pdf", ".docx", ".pptx", ".xlsx", ".csv", ".txt", ".md", ".html")
_TRANSFER = anyio.Lock()
# node-chat drops a file call 115s after sending it, so queuing ends early enough to copy.
_QUEUE_CUTOFF_SECONDS = 75
# Per socket operation: ends a stalled PUT, not a slow one.
_PUT_STALL_SECONDS = 30
_SAVE_FAILED = (
    "Saving did not finish. The user may not be allowed to add files to this folder, "
    "or the file may already be in the folder. Check with the user before calling "
    "this tool again."
)
_NOTHING_SAVED = (
    "Nothing was saved. The user may not be allowed to add files to this folder."
)
_CUT_NEW = (
    "The transfer did not finish. An unfinished entry may now hold this name, so the "
    "user can ask to replace it or choose another file_name. Check with the user "
    "before calling this tool again."
)
_CUT_REPLACE = (
    "The transfer did not finish. Check the file in the folder with the user before "
    "calling this tool again."
)

_META = merge_tool_meta(
    {
        "unique.app/icon": "IconBook",
        "unique.app/system-prompt": (
            "Choose this tool to save a file from the chat in a knowledge-base "
            "folder, only when the user asked for that."
        ),
    },
    ContextRequirements(required=[IDENTIFIER]),
)


class _RowRefused(Exception):
    """Unique refused the first upsert of a new file, so no entry exists."""


class _Unfinished(Exception):
    """A step after the first upsert failed, so the user was allowed to write."""


def _name_for(file: FileInput, file_name: str | None) -> str:
    name = (file_name or file.name or "").strip()
    if not name:
        raise ToolError("The file has no name. Pass file_name.")
    if "/" in name or "\\" in name:
        raise ToolError("The file name contains a path. Pass a plain file_name.")
    if not name.isprintable():
        raise ToolError(
            "The file name has a character that cannot be printed, such as a "
            "non-breaking space or a line break. Pass another file_name."
        )
    if len(name.encode()) > _MAX_NAME_BYTES:
        raise ToolError("The file name is too long. Pass a shorter file_name.")
    if PurePath(name).suffix.lower() not in _ACCEPT:
        raise ToolError(f"The file name must end with one of: {', '.join(_ACCEPT)}.")
    return name


def _new_key(name: str) -> str:
    """A key of its own, so that adding a file never takes the place of another."""
    path = PurePath(name)
    # Letters only: node-ingestion reads a run of digits in a key as a date.
    random = "".join(secrets.choice("abcdefghijklmnop") for _ in range(12))
    return f"{path.stem}-{random}{path.suffix}"


@contextlib.asynccontextmanager
async def _one_transfer(started: float) -> AsyncGenerator[None]:
    """One download and save at a time, so /tmp use stays bounded however many calls arrive."""
    try:
        _TRANSFER.acquire_nowait()
    except anyio.WouldBlock:
        left = started + _QUEUE_CUTOFF_SECONDS - anyio.current_time()
        try:
            with anyio.fail_after(max(left, 0)):
                await _TRANSFER.acquire()
        except TimeoutError:
            raise ToolError(
                "Another file is still being saved, so this one was not. Try again shortly."
            ) from None
    try:
        yield
    finally:
        _TRANSFER.release()


async def _folder(
    folder_path: str, *, user_id: str, company_id: str
) -> unique_sdk.Folder.FolderInfo:
    # The chat's approval shows the argument as sent, and an id would hide the folder.
    if folder_path.startswith("scope_"):
        raise ToolError(
            "folder_path takes a folder path, such as /Reports/2026, not a scope_ id. "
            "Pass the folder's path."
        )
    try:
        folder = await unique_sdk.Folder.get_info_async(
            user_id=user_id,
            company_id=company_id,
            folderPath="/" + folder_path.strip("/"),
        )
    except InvalidRequestError, UniquePermissionError:
        folder = None
    if not folder or not folder.get("id"):
        raise ToolError(
            f"No folder found at {folder_path!r}. Use content_tree to find it."
        )
    return folder


async def _shown_folder(
    folder: unique_sdk.Folder.FolderInfo, *, user_id: str, company_id: str
) -> str:
    """The full path, so the user sees where the file is. Never the id."""
    try:
        found = await unique_sdk.Folder.get_folder_path_async(
            user_id, company_id, folder["id"]
        )
        return f"folder {found['folderPath']}"
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("upload_file no folder path error_type=%s", type(exc).__name__)
        return f"folder {folder['name']}"


async def _files_named(
    name: str, folder_id: str, *, user_id: str, company_id: str
) -> list[Content]:
    """The files the user sees under this name, unfinished uploads included."""
    found = await search_contents_async(
        user_id=user_id,
        company_id=company_id,
        chat_id=None,
        where={
            "ownerId": {"equals": folder_id},
            "OR": [{"key": {"equals": name}}, {"title": {"equals": name}}],
        },
        include_failed_content=True,
    )
    return [file for file in found if (file.title or file.key) == name]


def _cited(
    content_id: str, name: str, key: str, message: str, folder_id: str, number: int = 1
) -> TextContent:
    """A knowledge-base reference. Its text is all Unique AI reads, so the message goes in."""
    unique_ai = is_unique_ai_client()
    cite = (
        "cite it with its [source<number>] marker"
        if unique_ai
        else "link it with this url"
    )
    chunk = ContentChunk(
        id=content_id,
        title=name,
        key=key,
        text=f"{message} When you mention the file, {cite}.",
    )
    return chunk_to_text_content(
        chunk,
        number,
        frontend_base_url=get_settings().frontend_base_url_str(),
        scope_id=folder_id,
        unique_ai_client=unique_ai,
    )


def _is_plain_upload(file: Content, name: str) -> bool:
    """A synced file carries its source's url or a key of its own, and replacing it cuts it off."""
    path = PurePath(name)
    ours = rf"{re.escape(path.stem)}-[a-p]{{12}}{re.escape(path.suffix)}"
    return not file.url and (file.key == name or bool(re.fullmatch(ours, file.key)))


def _save(
    path: Path,
    *,
    key: str,
    name: str,
    folder_id: str,
    user_id: str,
    company_id: str,
    is_new: bool,
) -> str:
    """Like the SDK's upload_file, which cannot give a file a key other than its name."""
    mime_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    row: unique_sdk.Content.Input = {"key": key, "title": name, "mimeType": mime_type}
    # Keep synchronous: the SDK's async client adds a service id that the upsert route refuses.
    try:
        created = unique_sdk.Content.upsert(
            user_id=user_id,
            company_id=company_id,
            input=row,
            scopeId=folder_id,
            versioningEnabled=True,
        )
    except unique_sdk.UniqueError as exc:
        # A 5xx or a lost connection can follow a created entry, so only a 4xx proves none.
        if is_new and 400 <= (exc.http_status or 0) < 500:
            raise _RowRefused from exc
        raise
    try:
        assert created.writeUrl is not None
        with path.open("rb") as body:
            response = requests.put(
                _apply_ingestion_upload_url_override(created.writeUrl),
                data=body,
                headers={
                    "X-Ms-Blob-Content-Type": mime_type,
                    "X-Ms-Blob-Type": "BlockBlob",
                },
                timeout=_PUT_STALL_SECONDS,
            )
        if response.status_code >= 400:
            raise RuntimeError(f"PUT failed with status {response.status_code}")
        unique_sdk.Content.upsert(
            user_id=user_id,
            company_id=company_id,
            input={**row, "byteSize": path.stat().st_size},
            fileUrl=created.readUrl,
            scopeId=folder_id,
            versioningEnabled=True,
        )
    except Exception as exc:
        raise _Unfinished from exc
    return created.id


@tool(
    name="upload_file",
    meta=_META,
    icons=tool_icons("file-up"),
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=False,
        open_world_hint=False,
    ),
)
async def upload_file(
    ctx: Context,
    file: Annotated[
        FileInput,
        Field(
            description="The file from this chat to save.",
            json_schema_extra=file_schema(max_size=_MAX_BYTES, accept=_ACCEPT),
        ),
    ],
    folder_path: Annotated[
        str,
        Field(
            min_length=1,
            description=(
                "Path of an existing folder to save in, such as /Reports/2026."
            ),
        ),
    ],
    file_name: Annotated[
        str | None,
        Field(description="Name to save the file as. Omit to keep its own name."),
    ] = None,
    replace: Annotated[
        bool,
        Field(
            description=(
                "Save as a new version of the file with this name. Set it only when "
                "the user asked to replace the file. The user is asked to confirm."
            )
        ),
    ] = False,
    elicitation: Elicitation = Depends(get_elicitation),
) -> ToolResult | InputRequiredResult:
    """Save a file from this chat in a knowledge-base folder. Everyone who can
    read that folder can then read the file, so call this only when the user
    asked to save the file and named the folder. It replaces a file only with
    replace=true, after the user confirms. The file becomes searchable after it
    has been processed.
    """
    started = anyio.current_time()
    cid: str | None = None
    try:
        settings = await get_unique_settings_async()
        company_id = settings.authcontext.get_confidential_company_id()
        user_id = settings.authcontext.get_confidential_user_id()
        cid = correlation_id(user_id, company_id)

        name = _name_for(file, file_name)
        folder = await _folder(folder_path, user_id=user_id, company_id=company_id)
        folder_id = folder["id"]
        found = await _files_named(
            name, folder_id, user_id=user_id, company_id=company_id
        )
        if found and not replace:
            taken = (
                f"{name} already exists in this folder, or an earlier upload of it did "
                "not finish. The user can choose another file_name"
            )
            can_replace = len(found) == 1 and _is_plain_upload(found[0], name)
            taken += " or ask to replace it." if can_replace else "."
            other = f"Another file shown as {name} in this folder."
            return ToolResult(
                content=[
                    _cited(
                        file_.id,
                        name,
                        file_.key,
                        other if number > 1 else taken,
                        folder_id,
                        number,
                    )
                    for number, file_ in enumerate(found, start=1)
                ],
                is_error=True,
            )
        if len(found) > 1:
            raise ToolError(
                f"Several files in this folder match {name}, so nothing was saved. "
                "Ask the user which file_name to use."
            )
        if found:
            if not _is_plain_upload(found[0], name):
                raise ToolError(
                    f"{name} in this folder cannot be replaced. This tool can replace only "
                    "a file whose stored name matches and that was not synced from "
                    "another system. The user can choose another file_name."
                )
            shown = await _shown_folder(folder, user_id=user_id, company_id=company_id)
            # Before fetch_file: the file link is short-lived.
            answer = await elicitation.confirm(
                ctx,
                f'Replace "{name}" in {shown} with the new file?',
                agree="Replace the file",
                decline="Keep the current file",
                nothing_happened="The file was not replaced.",
            )
            if needs_answer(answer):
                return answer
        key = found[0].key if found else _new_key(name)
        async with _one_transfer(started):
            # The folder can change while a question is open or another upload runs.
            now = await _files_named(
                name, folder_id, user_id=user_id, company_id=company_id
            )
            if [(f.id, f.key) for f in now] != [(f.id, f.key) for f in found] or (
                now and not _is_plain_upload(now[0], name)
            ):
                raise ToolError(
                    f"{name} changed in this folder while this call ran, "
                    "so nothing was saved."
                )
            async with fetch_file(file) as path:
                try:
                    # A cancelled call waits here, so the file outlives the thread that reads it.
                    content_id = await anyio.to_thread.run_sync(
                        functools.partial(
                            _save,
                            path,
                            key=key,
                            name=name,
                            folder_id=folder_id,
                            user_id=user_id,
                            company_id=company_id,
                            is_new=not found,
                        )
                    )
                except _RowRefused as exc:
                    _LOGGER.warning(
                        "upload_file refused correlation_id=%s error_type=%s",
                        cid,
                        type(exc.__cause__).__name__,
                    )
                    raise ToolError(_NOTHING_SAVED) from None
                except _Unfinished as exc:
                    # Class only: an upload error's text can hold the write link and its key.
                    _LOGGER.error(
                        "upload_file save failed correlation_id=%s error_type=%s",
                        cid,
                        type(exc.__cause__).__name__,
                    )
                    raise ToolError(_CUT_REPLACE if found else _CUT_NEW) from None
                except UniquePermissionError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    # Class only: an upload error's text can hold the write link and its key.
                    _LOGGER.error(
                        "upload_file save failed correlation_id=%s error_type=%s",
                        cid,
                        type(exc).__name__,
                    )
                    raise ToolError(_SAVE_FAILED) from None
        _LOGGER.info(
            "upload_file complete correlation_id=%s content_id=%s size=%s",
            cid,
            content_id,
            file.size,
        )
        if found and found[0].ingestion_state == "FINISHED":
            outcome = (
                f"Replaced {name}. If the content changed, the old version is kept."
            )
        elif found:
            outcome = (
                f"Saved {name} over an earlier upload that had not finished uploading "
                "or processing, so there may be no older version to go back to."
            )
        elif replace:
            outcome = (
                f"Added {name} to the folder. Nothing was replaced: the user has no file "
                "with that name there that they can see."
            )
        else:
            outcome = f"Added {name} to the folder."
        saved = (
            f"{outcome} content_id: {content_id}. It becomes searchable once processed, "
            "and content_tree can take a few minutes to list it."
        )
        return ToolResult(content=[_cited(content_id, name, key, saved, folder_id)])
    except ToolError:
        raise
    except UniquePermissionError:
        raise ToolError(
            "The user is not allowed to add files to this folder."
        ) from None
    except Exception as exc:  # noqa: BLE001
        # Class only: an error's text can hold a secret link.
        _LOGGER.error(
            "upload_file error correlation_id=%s error_type=%s", cid, type(exc).__name__
        )
        return ToolResult(content=UNEXPECTED_ERROR_MESSAGE, is_error=True)
