"""The calls to Unique's folder and content routes that several file operations share."""

import re

from pydantic import TypeAdapter

from unique_workspace_mcp.upstream import ContentPage
from unique_workspace_mcp.upstream import FolderPage
from unique_workspace_mcp.upstream import FolderPath
from unique_workspace_mcp.upstream import Upstream

# The largest page both routes serve.
PAGE_SIZE = 100
# Notes for the search index, which are not part of the document.
_INDEX_NOTES = re.compile(r"<\|(info|document)\|>.*?<\|/\1\|>", re.DOTALL)
_FOLDER_PAGE = TypeAdapter(FolderPage)
_FOLDER_PATH = TypeAdapter(FolderPath)
_CONTENT_PAGE = TypeAdapter(ContentPage)


async def folders_in(
    upstream: Upstream, folder_id: str | None, *, skip: int = 0, take: int = PAGE_SIZE
) -> FolderPage:
    params: dict[str, str | int | float | bool] = {"skip": skip, "take": take}
    if folder_id is not None:
        params["parentId"] = folder_id
    return await upstream.request("GET", "/folder/infos", _FOLDER_PAGE, params=params)


async def files_in(
    upstream: Upstream, folder_id: str | None, *, skip: int = 0, take: int = PAGE_SIZE
) -> ContentPage:
    """The files directly in the folder. The root holds only folders."""
    if folder_id is None:
        return ContentPage(content_infos=[], total_count=0)
    return await search_files(upstream, directly_in(folder_id), skip=skip, take=take)


async def search_files(
    upstream: Upstream, metadata_filter: dict[str, object], *, skip: int = 0, take: int = PAGE_SIZE
) -> ContentPage:
    return await upstream.request(
        "POST",
        "/content/infos",
        _CONTENT_PAGE,
        json={"metadataFilter": metadata_filter, "skip": skip, "take": take},
    )


async def path_of(upstream: Upstream, folder_id: str) -> str:
    answer = await upstream.request("GET", f"/folder/{folder_id}/path", _FOLDER_PATH)
    return "/" + answer.folder_path.strip("/")


def directly_in(folder_id: str) -> dict[str, object]:
    return {
        "and": [
            anywhere_in(folder_id),
            {"path": ["folderIdPath"], "operator": "notContains", "value": f"{folder_id}/"},
        ]
    }


def anywhere_in(folder_id: str) -> dict[str, object]:
    return {"path": ["folderIdPath"], "operator": "contains", "value": folder_id}


def named(name: str, *, operator: str = "equals") -> dict[str, object]:
    return {
        "or": [
            {"path": ["title"], "operator": operator, "value": name},
            {"path": ["key"], "operator": operator, "value": name},
        ]
    }


def without_index_notes(text: str) -> str:
    return _INDEX_NOTES.sub("", text).strip()
