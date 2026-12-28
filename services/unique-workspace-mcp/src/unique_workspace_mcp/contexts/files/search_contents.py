import asyncio
from http import HTTPStatus
from typing import ClassVar, Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import TypeAdapter
from pydantic import ValidationError

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.knowledge_base import anywhere_in
from unique_workspace_mcp.contexts.files.knowledge_base import path_of
from unique_workspace_mcp.contexts.files.knowledge_base import without_index_notes
from unique_workspace_mcp.contexts.files.locate import FOLDER_ID_PREFIX
from unique_workspace_mcp.contexts.files.locate import locate
from unique_workspace_mcp.contexts.files.models import join
from unique_workspace_mcp.contexts.files.models import ROOT
from unique_workspace_mcp.contexts.files.models import StoredFile
from unique_workspace_mcp.upstream import SearchHit
from unique_workspace_mcp.upstream import SearchHits
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError

# About 25,000 tokens, so one search cannot fill the client's context.
_MOST_CHARS = 100_000
# A file uploaded to a chat is in no folder and not part of the knowledge base.
_IN_A_FOLDER: dict[str, object] = {"path": ["folderId"], "operator": "isNotNull", "value": ""}
_HITS = TypeAdapter(SearchHits)


async def search_contents(
    upstream: Upstream,
    query: str,
    *,
    target: str,
    metadata_filter: dict[str, object] | None,
    limit: int,
) -> Findings:
    """The passages that fit `query` best, by meaning and by words, in the folder and everything
    below it, or in the one file.
    """
    conditions = [_IN_A_FOLDER]
    if metadata_filter is not None:
        conditions.append(_checked(metadata_filter))
    request: dict[str, object] = {
        "searchString": query,
        "searchType": "COMBINED",
        "language": "english",
        "limit": limit,
    }
    place = await locate(upstream, target)
    if isinstance(place, StoredFile):
        request["contentIds"] = [place.id]
    elif place != ROOT:
        conditions.append(anywhere_in(place.scope_id))
    request["metaDataFilter"] = {"and": conditions}

    hits = (await upstream.request("POST", "/search/search", _HITS, json=request)).data
    shown = _fitting(hits)
    folder_ids = sorted({folder_id for hit in shown if (folder_id := _folder_id(hit))})
    paths = dict(
        zip(
            folder_ids,
            await asyncio.gather(*(_path_if_visible(upstream, key) for key in folder_ids)),
            strict=True,
        )
    )
    return Findings(
        passages=[
            Passage(
                id=hit.id,
                name=(name := hit.title or hit.key),
                path=join(folder_path, name) if folder_path else None,
                pages=_pages(hit),
                link=upstream.page_of(folder_id, hit.id) if folder_id else None,
                text=without_index_notes(hit.text),
            )
            for hit in shown
            for folder_id in [_folder_id(hit)]
            for folder_path in [paths.get(folder_id) if folder_id else None]
        ],
        left_out=len(hits) - len(shown),
    )


def _fitting(hits: list[SearchHit]) -> list[SearchHit]:
    total = 0
    for index, hit in enumerate(hits):
        total += len(hit.text)
        if index and total > _MOST_CHARS:
            return hits[:index]
    return hits


def _folder_id(hit: SearchHit) -> str | None:
    id_path = (hit.metadata or {}).get("folderIdPath")
    if not isinstance(id_path, str):
        return None
    folder_id = id_path.rpartition("/")[2]
    return folder_id if folder_id.startswith(FOLDER_ID_PREFIX) else None


async def _path_if_visible(upstream: Upstream, folder_id: str) -> str | None:
    """A file can be shared with a user who may not see its folder. The passage still counts."""
    try:
        return await path_of(upstream, folder_id)
    except UpstreamError as error:
        if error.status_code in {HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND}:
            return None
        raise


class Passage(BaseModel):
    """A part of a file that fits the search."""

    id: str = Field(description="The file's id. read_file and the other file tools take it.")
    name: str = Field(description="The file's name.")
    path: str | None = Field(
        description="The file's path. Null when its folder is not visible to the user."
    )
    pages: str | None = Field(description="The page or pages it is on, `12` or `12-13`, if known.")
    link: str | None = Field(description="The file in Unique, to cite it by. Null if unknown.")
    text: str = Field(description="The passage, as Unique extracted it from the file.")


def _pages(hit: SearchHit) -> str | None:
    first, last = hit.start_page or 0, hit.end_page or 0
    if first < 1:
        return None
    return f"{first}-{last}" if last > first else str(first)


class Findings(BaseModel):
    """What a search found."""

    passages: list[Passage] = Field(description="The passages, the best first.")
    left_out: int = Field(
        description="How many more passages were found but not returned, to keep the answer short. "
        "Search a smaller folder or more precisely to see them."
    )


type _Condition = _Statement | _And | _Or


class _Strict(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class _Statement(_Strict):
    path: list[str] = Field(min_length=1)
    operator: Literal[
        "equals",
        "notEquals",
        "greaterThan",
        "greaterThanOrEqual",
        "lessThan",
        "lessThanOrEqual",
        "in",
        "notIn",
        "overlaps",
        "notOverlaps",
        "contains",
        "notContains",
        "isNull",
        "isNotNull",
        "isEmpty",
        "isNotEmpty",
        "nested",
    ]
    value: str | int | float | bool | list[str] | list[int | float] | _Condition


class _And(_Strict):
    all_of: list[_Condition] = Field(alias="and", min_length=1)


class _Or(_Strict):
    any_of: list[_Condition] = Field(alias="or", min_length=1)


_CONDITION: TypeAdapter[object] = TypeAdapter(_Condition)


def _checked(metadata_filter: dict[str, object]) -> dict[str, object]:
    try:
        _ = _CONDITION.validate_python(metadata_filter)
    except ValidationError:
        raise FileSystemError(
            "metadata_filter needs path as a list, operator and value, such as "
            '{"path": ["mimeType"], "operator": "equals", "value": "application/pdf"}, or several '
            'of these in {"and": […]} or {"or": […]}.'
        ) from None
    return metadata_filter
