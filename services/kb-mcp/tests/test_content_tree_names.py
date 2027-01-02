"""content_tree shows a file's title, not its stored key, over the real tree classes."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kb_mcp.common import tree_cache as ct_cache
from kb_mcp.tools.content_metadata.config import ContentMetadataToolConfig
from kb_mcp.tools.content_metadata.tool import content_metadata
from kb_mcp.tools.content_tree.config import ContentTreeToolConfig
from kb_mcp.tools.content_tree.tool import content_tree

pytestmark = pytest.mark.ai

_SDK = "unique_toolkit.experimental.components.content_tree.functions.unique_sdk"
_KEY = "report-abcdefghijkl.pdf"


def _content(id_: str, key: str, title: str | None = None) -> dict[str, Any]:
    return {
        "id": id_,
        "object": "content",
        "key": key,
        "title": title,
        "byteSize": 1,
        "mimeType": "application/pdf",
        "ownerId": "scope_docs",
        "createdAt": "2024-01-01T00:00:00Z",
        "updatedAt": "2024-01-01T00:00:00Z",
        "metadata": {"folderIdPath": "uniquepathid://scope_docs"},
    }


@pytest.fixture
def files() -> list[dict[str, Any]]:
    return [_content("c1", _KEY, "report.pdf")]


@pytest.fixture(autouse=True)
def knowledge_base(files: list[dict[str, Any]]) -> Iterator[None]:
    """One folder, Docs, holding `files`."""

    async def folders(**kwargs: Any) -> dict[str, Any]:
        page = (
            []
            if kwargs.get("parentId")
            else [{"id": "scope_docs", "name": "Docs", "parentId": None}]
        )
        return {"folderInfos": page, "totalCount": len(page)}

    async def contents(**kwargs: Any) -> dict[str, Any]:
        return {"contentInfos": files, "totalCount": len(files)}

    settings = MagicMock()
    settings.authcontext.get_confidential_company_id.return_value = "company-1"
    settings.authcontext.get_confidential_user_id.return_value = "user-1"
    identity = AsyncMock(return_value=settings)
    ct_cache._tree_cache = None
    with (
        patch(f"{_SDK}.Folder.get_infos_async", side_effect=folders),
        patch(f"{_SDK}.Content.get_infos_async", side_effect=contents),
        patch("unique_sdk.Folder.get_info_async", new=AsyncMock()),
        patch("kb_mcp.tools.content_tree.tool.get_unique_settings_async", identity),
        patch("kb_mcp.tools.content_metadata.tool.get_unique_settings_async", identity),
    ):
        yield
    ct_cache._tree_cache = None


async def _run(mode: Any, **kwargs: Any) -> str:
    result = await content_tree(mode=mode, config=ContentTreeToolConfig(), **kwargs)
    assert not result.is_error, result.content
    return result.content[0].text  # pyright: ignore[reportAttributeAccessIssue]


# Unscoped rows start at the knowledge-base root, scoped ones at the folder.
_SCOPES = [(None, "Docs/"), ("scope_docs", "")]


@pytest.mark.parametrize(("folder_path", "prefix"), _SCOPES)
async def test_every_mode_shows_the_title(folder_path: str | None, prefix: str) -> None:
    tree = await _run("tree", folder_path=folder_path)
    assert "report.pdf" in tree
    assert _KEY not in tree

    listed = await _run("list", folder_path=folder_path)
    assert listed == f"[{prefix}report.pdf](unique://content/c1) (content_id=c1)"

    found = await _run(
        "search", folder_path=folder_path, query="report.pdf", match_on="key"
    )
    assert f"[{prefix}report.pdf](" in found
    assert "score=1.00" in found


async def test_search_of_a_partial_walk_matches_the_title() -> None:
    with patch(
        "unique_toolkit.experimental.components.content_tree.schemas."
        "FolderWalkSnapshot.copy",
        autospec=True,
        side_effect=lambda snapshot, **_: type(snapshot)(
            files=list(snapshot.files),
            folder_paths=list(snapshot.folder_paths),
            complete=False,
        ),
    ):
        found = await _run("search", query="report.pdf", match_on="key")

    assert "incomplete" in found
    assert "[Docs/report.pdf](" in found


@pytest.mark.parametrize(
    "files",
    [[_content("c1", "a/b/c.pdf", "Q1/Q2 report.pdf")]],
)
@pytest.mark.parametrize("folder_path", [None, "scope_docs"])
async def test_a_slash_in_title_or_key_adds_no_folder(folder_path: str | None) -> None:
    tree = await _run("tree", folder_path=folder_path)

    assert tree.splitlines()[-1].endswith("── Q1_Q2 report.pdf")
    assert len(tree.splitlines()) == (3 if folder_path is None else 2)


@pytest.mark.parametrize(
    "files",
    [[_content("c1", _KEY, "report.pdf"), _content("c2", "report.pdf", "report.pdf")]],
)
@pytest.mark.parametrize("folder_path", [None, "scope_docs"])
async def test_two_files_with_one_title_both_show(folder_path: str | None) -> None:
    tree = await _run("tree", folder_path=folder_path)
    assert "report.pdf (content_id=c1)" in tree
    assert "report.pdf (content_id=c2)" in tree

    listed = await _run("list", folder_path=folder_path)
    assert "(content_id=c1)" in listed
    assert "(content_id=c2)" in listed


@pytest.mark.parametrize(
    "files",
    [[_content("c1", "plain.pdf"), _content("c2", "empty-title.pdf", "")]],
)
async def test_the_key_is_shown_without_a_title() -> None:
    listed = await _run("list")

    assert "[Docs/plain.pdf](" in listed
    assert "[Docs/empty-title.pdf](" in listed


@pytest.mark.parametrize("mode", ["tree", "list", "search"])
async def test_a_metadata_filter_on_key_still_reads_the_stored_key(mode: str) -> None:
    text = await _run(
        mode,
        metadata_filter={"path": ["key"], "operator": "equals", "value": _KEY},
        **({"query": "report"} if mode == "search" else {}),
    )

    assert "report.pdf" in text


async def test_titles_show_when_content_metadata_filled_the_cache() -> None:
    await content_metadata(config=ContentMetadataToolConfig())

    assert "[Docs/report.pdf](" in await _run("list")
