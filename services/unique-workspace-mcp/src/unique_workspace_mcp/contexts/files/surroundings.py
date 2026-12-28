import asyncio
from http import HTTPStatus

from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.files.knowledge_base import folders_in
from unique_workspace_mcp.contexts.files.knowledge_base import path_of
from unique_workspace_mcp.contexts.files.models import Entry
from unique_workspace_mcp.contexts.files.models import ROOT
from unique_workspace_mcp.upstream import FolderInfo
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError
from unique_workspace_mcp.upstream import UserDetails

_MOST_FOLDERS = 50
_NOT_FOR_THE_USER = frozenset(
    {HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY}
)
_FOLDER = TypeAdapter(FolderInfo)
_USER = TypeAdapter(UserDetails)


async def look_around(upstream: Upstream) -> Surroundings:
    """Who the user is and where their files are."""
    user, home, top = await asyncio.gather(
        _details(upstream), _home(upstream), folders_in(upstream, None, take=_MOST_FOLDERS)
    )
    return Surroundings(
        name=user.display_name,
        email=user.email,
        home_folder=home,
        top_folders=[Entry.of_folder(info, ROOT.path).path for info in top.folder_infos],
        more_top_folders=max(0, top.total_count - len(top.folder_infos)),
    )


async def _details(upstream: Upstream) -> UserDetails:
    try:
        return await upstream.request("GET", f"/users/{upstream.user.user_id}", _USER)
    except UpstreamError as error:
        if error.status_code in _NOT_FOR_THE_USER:
            return UserDetails()
        raise


async def _home(upstream: Upstream) -> str | None:
    # Unique's own name for the caller's home, whatever the folder is called.
    alias = f"/home-{upstream.user.user_id}"
    try:
        info = await upstream.request("GET", "/folder/info", _FOLDER, params={"folderPath": alias})
        return await path_of(upstream, info.id)
    except UpstreamError as error:
        if error.status_code in {HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND}:
            return None
        raise


class Surroundings(BaseModel):
    """The signed-in user and their part of the knowledge base."""

    name: str | None = Field(description="The user's name.")
    email: str | None = Field(description="The user's email address.")
    home_folder: str | None = Field(
        description="The path of the user's private folder, which other users cannot see. Null "
        "when they have none yet."
    )
    top_folders: list[str] = Field(description="The paths of the folders at the root.")
    more_top_folders: int = Field(description="How many more there are. List them with ls.")
