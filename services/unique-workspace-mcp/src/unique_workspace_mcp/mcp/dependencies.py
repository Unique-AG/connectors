from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_access_token

from unique_workspace_mcp.contexts import Links
from unique_workspace_mcp.contexts import SpaceDirectory
from unique_workspace_mcp.contexts import SpaceSettings
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import Upstreams

_COMPANY_CLAIM = "urn:zitadel:iam:user:resourceowner:id"


def get_user() -> UniqueUser:
    """Who signed in, of whichever company. The token names both."""
    token = get_access_token()
    if token is None:
        raise ToolError("Sign in to Unique first.")
    claims = cast(dict[str, object], token.claims)
    user_id, company_id = claims.get("sub"), claims.get(_COMPANY_CLAIM)
    if not isinstance(user_id, str) or not isinstance(company_id, str):
        raise ToolError("The sign-in does not name a Unique user and company. Sign in again.")
    return UniqueUser(company_id=company_id, user_id=user_id, access_token=token.token)


def get_upstream(ctx: Context = CurrentContext(), user: UniqueUser = Depends(get_user)) -> Upstream:
    return upstream_of(ctx, user)


def upstream_of(ctx: Context, user: UniqueUser) -> Upstream:
    return cast(Upstreams, ctx.lifespan_context["upstreams"]).of(user)


def get_links(ctx: Context = CurrentContext()) -> Links:
    return cast(Links, ctx.lifespan_context["links"])


def get_spaces(ctx: Context = CurrentContext()) -> SpaceDirectory:
    return cast(SpaceDirectory, ctx.lifespan_context["spaces"])


def get_space_settings(ctx: Context = CurrentContext()) -> SpaceSettings:
    return cast(SpaceSettings, ctx.lifespan_context["space_settings"])


async def require_space(
    directory: SpaceDirectory, upstream: Upstream, *, user: UniqueUser, space_id: str
) -> None:
    """Unique takes any space of the company, and blocks each run the user has no access for."""
    if all(space.id != space_id for space in await directory.spaces(upstream, user)):
        raise ToolError(f"The user has no space {space_id}. list_spaces shows theirs.")
