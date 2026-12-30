import asyncio
import unicodedata

from pydantic import BaseModel
from pydantic import Field

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.knowledge_base import anywhere_in
from unique_workspace_mcp.contexts.files.knowledge_base import name_contains
from unique_workspace_mcp.contexts.files.knowledge_base import path_of
from unique_workspace_mcp.contexts.files.knowledge_base import search_files
from unique_workspace_mcp.contexts.files.locate import FOLDER_ID_PREFIX
from unique_workspace_mcp.contexts.files.locate import locate_folder
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.contexts.files.models import shown_name
from unique_workspace_mcp.upstream import Upstream


async def find_files(
    upstream: Upstream, name: str, *, target: str, offset: int, limit: int
) -> Matches:
    """The files below the folder whose name contains every word of `name`."""
    folder = await locate_folder(upstream, target)
    words = name.split()
    if not words:
        raise FileSystemError("Give at least one word of the file's name.")
    wanted: list[object] = [name_contains(words)]
    if folder.id is not None:
        wanted.append(anywhere_in(folder.id))
    page = await search_files(upstream, {"and": wanted}, skip=offset, take=limit)
    # A file of a chat is in no folder, and a renamed file still matches by its old key.
    stored = [
        (info, info.owner_id)
        for info in page.content_infos
        if info.owner_id is not None
        and info.owner_id.startswith(FOLDER_ID_PREFIX)
        and all(_plain(word) in _plain(shown_name(info)) for word in words)
    ]
    folder_ids = sorted({folder_id for _, folder_id in stored})
    paths = dict(
        zip(
            folder_ids,
            await asyncio.gather(*(path_of(upstream, folder_id) for folder_id in folder_ids)),
            strict=True,
        )
    )
    end = offset + len(page.content_infos)
    return Matches(
        files=[Entry.of_file(info, paths[folder_id]) for info, folder_id in stored],
        next_offset=end if page.content_infos and end < page.total_count else None,
    )


def _plain(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


class Matches(BaseModel):
    """One page of the files whose name matches."""

    files: list[Entry] = Field(description="The matching files.")
    next_offset: int | None = Field(
        description="Pass it as offset for the next page. Null on the last one."
    )
