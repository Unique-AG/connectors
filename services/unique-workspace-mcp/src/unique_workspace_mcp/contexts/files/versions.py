from datetime import datetime

from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.files.errors import MissingPathError
from unique_workspace_mcp.contexts.files.knowledge_base import PAGE_SIZE
from unique_workspace_mcp.contexts.files.knowledge_base import paths_of
from unique_workspace_mcp.contexts.files.list_folder import describe
from unique_workspace_mcp.contexts.files.locate import locate_file
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.upstream import ContentInfo
from unique_workspace_mcp.upstream import ContentVersion
from unique_workspace_mcp.upstream import ContentVersions
from unique_workspace_mcp.upstream import Upstream

_VERSIONS = TypeAdapter(ContentVersions)
_RESTORED = TypeAdapter(ContentInfo)


async def list_versions(upstream: Upstream, target: str, *, offset: int, limit: int) -> Versions:
    """One page of the file's earlier versions, the newest first."""
    file = await locate_file(upstream, target)
    # One more than asked for shows whether there is a next page: Unique gives no total.
    found = await _versions(upstream, file.id, skip=offset, take=min(limit + 1, PAGE_SIZE))
    shown = found[:limit]
    folders = await paths_of(upstream, (version.owner_id for version in shown))
    more = len(found) > limit or len(found) == PAGE_SIZE
    return Versions(
        path=file.path,
        id=file.id,
        versions=[
            Version(
                version_id=version.id,
                number=version.version_number,
                name=version.title or version.key,
                folder=folders[version.owner_id],
                size_bytes=version.byte_size,
                replaced_at=version.archived_at,
            )
            for version in shown
        ],
        next_offset=offset + len(shown) if more else None,
    )


async def restore_version(upstream: Upstream, target: str, version_id: str) -> Entry:
    """Makes an earlier version the file's content again. Unique keeps the current one."""
    file = await locate_file(upstream, target)
    skip = 0
    while found := await _versions(upstream, file.id, skip=skip, take=PAGE_SIZE):
        if any(version.id == version_id for version in found):
            break
        skip += len(found)
    else:
        raise MissingPathError(
            f"{file.path} has no version {version_id}. list_versions shows those it has."
        )
    _ = await upstream.request("POST", f"/content/versions/{version_id}/restore", _RESTORED)
    return await describe(upstream, file.id)


async def _versions(
    upstream: Upstream, content_id: str, *, skip: int, take: int
) -> list[ContentVersion]:
    answer = await upstream.request(
        "GET", f"/content/{content_id}/versions", _VERSIONS, params={"skip": skip, "take": take}
    )
    return answer.data


class Version(BaseModel):
    """An earlier state of a file."""

    version_id: str = Field(description="For restore_version.")
    number: int = Field(description="Counts up from the oldest.")
    name: str = Field(description="The file's name at the time.")
    folder: str | None = Field(
        description="The folder it was in, where restoring puts the file back. Null when the user "
        "cannot see it."
    )
    size_bytes: int | None = Field(description="Its size.")
    replaced_at: datetime = Field(description="When a newer version took its place.")


class Versions(BaseModel):
    """One page of a file's earlier versions."""

    path: str = Field(description="The file's path.")
    id: str = Field(description="The file's id.")
    versions: list[Version] = Field(
        description="The earlier versions, the newest first. The current one is not among them."
    )
    next_offset: int | None = Field(
        description="Pass it as offset for the next page. Null on the last one."
    )
