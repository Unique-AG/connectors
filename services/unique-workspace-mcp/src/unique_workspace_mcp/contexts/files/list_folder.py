from pydantic import BaseModel
from pydantic import Field

from unique_workspace_mcp.contexts.files.knowledge_base import files_in
from unique_workspace_mcp.contexts.files.knowledge_base import folders_in
from unique_workspace_mcp.contexts.files.locate import locate
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.contexts.files.models import StoredFile
from unique_workspace_mcp.upstream import Upstream


async def list_folder(upstream: Upstream, target: str, *, offset: int, limit: int) -> Listing:
    """One page of what is directly in the folder, its folders before its files."""
    found = await locate(upstream, target)
    if isinstance(found, StoredFile):
        entry = Entry.of_file(found.info, found.folder.path)
        return Listing(path=found.path, entries=[entry], total=1, next_offset=None)
    folders = await folders_in(upstream, found.id, skip=offset, take=limit)
    entries = [Entry.of_folder(info, found.path) for info in folders.folder_infos]
    files = await files_in(
        upstream,
        found.id,
        skip=max(0, offset - folders.total_count),
        # Always one, for the total.
        take=max(1, limit - len(entries)),
    )
    if len(entries) < limit:
        entries += [Entry.of_file(info, found.path) for info in files.content_infos]
    total = folders.total_count + files.total_count
    end = offset + len(entries)
    return Listing(
        path=found.path,
        entries=entries,
        total=total,
        next_offset=end if entries and end < total else None,
    )


async def describe(upstream: Upstream, target: str) -> Entry:
    found = await locate(upstream, target)
    if isinstance(found, StoredFile):
        return Entry.of_file(found.info, found.folder.path)
    return Entry(kind="folder", id=found.id or "", name=found.name, path=found.path)


class Listing(BaseModel):
    """One page of a folder."""

    path: str = Field(description="The folder that was listed.")
    entries: list[Entry] = Field(description="Its folders, then its files.")
    total: int = Field(description="How many folders and files it holds in all.")
    next_offset: int | None = Field(
        description="Pass it as offset for the next page. Null on the last one."
    )
