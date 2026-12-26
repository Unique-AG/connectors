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


def get_user(ctx: Context = CurrentContext()) -> UniqueUser:
    """Who signed in. Only a server without sign-in has a local user, for development."""
    token = get_access_token()
    if token is None:
        local = cast(UniqueUser | None, ctx.lifespan_context["local_user"])
        if local is None:
            raise ToolError("Sign in to Unique first.")
        return local
    claims = cast(dict[str, object], token.claims)
    user_id, company_id = claims.get("sub"), claims.get(_COMPANY_CLAIM)
    if not isinstance(user_id, str) or not isinstance(company_id, str):
        raise ToolError("The sign-in does not name a Unique user and company. Sign in again.")
    return UniqueUser(company_id=company_id, user_id=user_id)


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
