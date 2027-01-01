"""A content tree that shows each file by its title, falling back to its stored key."""

from __future__ import annotations

from dataclasses import replace
from pathlib import PurePosixPath
from typing import Any, override

from unique_toolkit.content.schemas import ContentInfo
from unique_toolkit.experimental.components.content_tree import ContentTree, FuzzyMatch
from unique_toolkit.experimental.components.content_tree.schemas import (
    FolderWalkSnapshot,
    MatchTarget,
)


def shown_name(info: ContentInfo) -> str:
    """The name the user knows the file by. A "/" in a title must not read as a folder."""
    title = info.title
    return title.replace("/", "_") if title and title != "." else info.key


def _shown_path(info: ContentInfo, path: PurePosixPath) -> PurePosixPath:
    # The walks build folder / key, and a key with "/" in it added several segments.
    folder = path.parts[: len(path.parts) - len(PurePosixPath(info.key).parts)]
    return PurePosixPath(*folder, shown_name(info))


class NamedContentTree(ContentTree):
    """``ContentTree`` showing ``shown_name``; rows keep their stored ``ContentInfo``."""

    @override
    async def resolve_visible_file_paths_via_folders_async(
        self,
        *,
        metadata_filter: dict[str, Any] | None = None,
        max_depth: int | None = None,
        timeout: float | None = None,
        max_concurrent_directory_listings: int = 25,
    ) -> FolderWalkSnapshot:
        snapshot = await super().resolve_visible_file_paths_via_folders_async(
            metadata_filter=metadata_filter,
            max_depth=max_depth,
            timeout=timeout,
            max_concurrent_directory_listings=max_concurrent_directory_listings,
        )
        return FolderWalkSnapshot(
            files=[(info, _shown_path(info, path)) for info, path in snapshot.files],
            folder_paths=snapshot.folder_paths,
            complete=snapshot.complete,
        )

    @override
    async def search_visible_files_fuzzy_async(
        self,
        query: str,
        *,
        limit: int = 10,
        min_score: float = 0.6,
        match_on: MatchTarget = "both",
        case_sensitive: bool = False,
        metadata_filter: dict[str, Any] | None = None,
        max_concurrent_scope_lookups: int = 25,
    ) -> list[FuzzyMatch]:
        snapshot = await self.resolve_visible_file_paths_via_folders_async(
            metadata_filter=metadata_filter,
            max_concurrent_directory_listings=max_concurrent_scope_lookups,
        )
        # The toolkit scores ``key``, so it gets copies; matches carry the stored rows.
        stored = {info.id: info for info, _path in snapshot.files}
        scorer = _SnapshotTree(
            FolderWalkSnapshot(
                files=[
                    (info.model_copy(update={"key": shown_name(info)}), path)
                    for info, path in snapshot.files
                ],
                folder_paths=snapshot.folder_paths,
                complete=snapshot.complete,
            ),
            company_id=self.company_id,
            user_id=self.user_id,
        )
        matches = await scorer.search_visible_files_fuzzy_async(
            query,
            limit=limit,
            min_score=min_score,
            match_on=match_on,
            case_sensitive=case_sensitive,
        )
        return [replace(m, content_info=stored[m.content_info.id]) for m in matches]


class _SnapshotTree(ContentTree):
    """Runs the toolkit's fuzzy search over rows already walked."""

    def __init__(
        self, snapshot: FolderWalkSnapshot, *, company_id: str, user_id: str
    ) -> None:
        super().__init__(company_id=company_id, user_id=user_id)
        self._snapshot = snapshot

    @override
    async def resolve_visible_file_paths_via_folders_async(
        self,
        *,
        metadata_filter: dict[str, Any] | None = None,
        max_depth: int | None = None,
        timeout: float | None = None,
        max_concurrent_directory_listings: int = 25,
    ) -> FolderWalkSnapshot:
        return self._snapshot
