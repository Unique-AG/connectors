import asyncio

from pydantic import BaseModel
from pydantic import Field

from unique_workspace_mcp.contexts.files.knowledge_base import files_in
from unique_workspace_mcp.contexts.files.knowledge_base import folders_in
from unique_workspace_mcp.contexts.files.knowledge_base import PAGE_SIZE
from unique_workspace_mcp.contexts.files.locate import locate_folder
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.contexts.files.models import Folder
from unique_workspace_mcp.upstream import ContentPage
from unique_workspace_mcp.upstream import Upstream

_PARALLEL_FOLDERS = 8


async def show_tree(
    upstream: Upstream, target: str, *, depth: int, max_entries: int, include_files: bool
) -> Tree:
    """The folder drawn as `tree` draws one, read level by level so a cut leaves out the deepest
    entries.
    """
    root = await locate_folder(upstream, target)
    children: dict[str, _Children] = {}
    level = [root]
    shown = 0
    slots = asyncio.Semaphore(_PARALLEL_FOLDERS)
    for _ in range(depth):
        # Folders past the limit would be read only to be dropped.
        read = level[: max(0, max_entries - shown)]
        pages = await asyncio.gather(
            *(_children(upstream, folder, include_files, slots=slots) for folder in read)
        )
        level = list[Folder]()
        for folder, page in zip(read, pages, strict=True):
            kept = page.entries[: max_entries - shown]
            shown += len(kept)
            children[folder.path] = _Children(entries=kept, total=page.total)
            level += [
                Folder(id=entry.id, name=entry.name, path=entry.path)
                for entry in kept
                if entry.kind == "folder"
            ]
    lines = [root.path, *_draw(root.path, children, prefix="")]
    cut = any(len(page.entries) < page.total for page in children.values())
    return Tree(path=root.path, tree="\n".join(lines), truncated=cut)


async def _children(
    upstream: Upstream, folder: Folder, include_files: bool, *, slots: asyncio.Semaphore
) -> _Children:
    async with slots:
        folders = await folders_in(upstream, folder.id)
        files = (
            await files_in(upstream, folder.id, take=PAGE_SIZE)
            if include_files
            else ContentPage(content_infos=[], total_count=0)
        )
    return _Children(
        entries=[
            *(Entry.of_folder(info, folder.path) for info in folders.folder_infos),
            *(Entry.of_file(info, folder.path) for info in files.content_infos),
        ],
        total=folders.total_count + files.total_count,
    )


def _draw(path: str, children: dict[str, _Children], *, prefix: str) -> list[str]:
    page = children.get(path)
    if page is None:
        return []
    lines: list[str] = []
    left_out = page.total - len(page.entries)
    for index, entry in enumerate(page.entries):
        last = index == len(page.entries) - 1 and left_out == 0
        lines.append(
            f"{prefix}{'└── ' if last else '├── '}{entry.name}{'/' * (entry.kind == 'folder')}"
        )
        if entry.kind == "folder":
            lines += _draw(entry.path, children, prefix=prefix + ("    " if last else "│   "))
    if left_out > 0:
        lines.append(f"{prefix}└── … {left_out} more")
    return lines


class _Children(BaseModel):
    entries: list[Entry]
    total: int


class Tree(BaseModel):
    """A folder and what is below it."""

    path: str = Field(description="The folder at the top.")
    tree: str = Field(description="The tree as text. A name ending in `/` is a folder.")
    truncated: bool = Field(
        description="Whether a folder that was opened holds more than is shown. List that folder "
        "for the rest."
    )
