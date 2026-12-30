"""The calls to Unique's folder and content routes that several file operations share."""

import asyncio
from collections.abc import Iterable
from http import HTTPStatus
import re
import unicodedata

from pydantic import TypeAdapter

from unique_workspace_mcp.upstream import ContentPage
from unique_workspace_mcp.upstream import FolderPage
from unique_workspace_mcp.upstream import FolderPath
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError

# The largest page both routes serve.
PAGE_SIZE = 100
# Notes for the search index, which are not part of the document.
_INDEX_NOTES = re.compile(r"<\|(info|document)\|>.*?<\|/\1\|>", re.DOTALL)
_REGEX_CHARACTERS = frozenset(".^$*+?()[]{}|\\")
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


def named(name: str) -> dict[str, object]:
    return {
        "or": [
            {"path": ["title"], "operator": "equals", "value": name},
            {"path": ["key"], "operator": "equals", "value": name},
        ]
    }


def name_contains(words: list[str]) -> dict[str, object]:
    """Names with every word, in any order and either case."""
    patterns = [_any_case(word) for word in words]
    return {
        "or": [
            {
                "and": [
                    {"path": [field], "operator": "contains", "value": pattern}
                    for pattern in patterns
                ]
            }
            for field in ("title", "key")
        ]
    }


def _any_case(word: str) -> str:
    """Unique reads the value of `contains` as a case-sensitive regular expression. A letter such
    as `ü` can be stored as one character or as `u` with a mark after it.
    """
    pattern = ""
    for char in unicodedata.normalize("NFC", word):
        whole = _either_case(char)
        parts = unicodedata.normalize("NFD", char)
        pattern += whole if parts == char else f"({whole}|{''.join(map(_either_case, parts))})"
    return pattern


def _either_case(char: str) -> str:
    if char in _REGEX_CHARACTERS:
        return f"\\{char}"
    forms = {form for form in (char, char.lower(), char.upper()) if len(form) == 1}
    return f"[{''.join(sorted(forms))}]" if len(forms) > 1 else char


async def paths_of(upstream: Upstream, folder_ids: Iterable[str]) -> dict[str, str | None]:
    """Each folder's path, or None where the user may not see the folder."""
    wanted = sorted(set(folder_ids))
    paths = await asyncio.gather(*(_path_if_visible(upstream, key) for key in wanted))
    return dict(zip(wanted, paths, strict=True))


async def _path_if_visible(upstream: Upstream, folder_id: str) -> str | None:
    try:
        return await path_of(upstream, folder_id)
    except UpstreamError as error:
        if error.status_code in {HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND}:
            return None
        raise


def without_index_notes(text: str) -> str:
    return _INDEX_NOTES.sub("", text).strip()
