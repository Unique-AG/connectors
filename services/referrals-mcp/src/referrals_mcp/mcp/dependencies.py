# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

import logging
from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_access_token

from referrals_mcp import contexts
from referrals_mcp.contexts import Credits
from referrals_mcp.contexts import CreditsLeft
from referrals_mcp.contexts import Jobs
from referrals_mcp.mcp.progress import ProgressBoard
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import Upstreams

_LOGGER = logging.getLogger(__name__)


def get_jobs(ctx: Context = CurrentContext()) -> Jobs:
    return cast(Jobs, ctx.lifespan_context["jobs"])


def get_upstream(ctx: Context = CurrentContext()) -> Upstream:
    """Unique as the pool's first user, for a call that belongs to no job and keeps nothing in
    a user's files.
    """
    upstreams = cast(Upstreams, ctx.lifespan_context["upstreams"])
    return upstreams.of(upstreams.pool[0])


def get_board(ctx: Context = CurrentContext()) -> ProgressBoard:
    return cast(ProgressBoard, ctx.lifespan_context["progress"])


def get_credits(ctx: Context) -> Credits | None:
    """None on a server that does not charge credits."""
    return cast(Credits | None, ctx.lifespan_context["credits"])


async def credits_left(ctx: Context, *, tool: str | None = None) -> CreditsLeft | None:
    """What the calling client has left, for a result to say, with what the research `tool` it is
    about cost; None where nothing is charged, or when it cannot be read: the result it is for is
    worth more.
    """
    account = get_credits(ctx)
    if account is None:
        return None
    client_id = paying_client(ctx)
    try:
        left = await account.left(client_id)
    except Exception:
        _LOGGER.warning("Could not read the credits left", exc_info=True)
        return None
    return left if tool is None else left.model_copy(update={"used": account.cost(tool)})


def paying_client(ctx: Context) -> str:
    """The id of the client whose credits a call spends. Only a server with sign-in charges."""
    token = get_access_token()
    if token is None:
        _refuse_lost_sign_in(ctx)
        raise RuntimeError("a server that charges credits has sign-in")
    return token.client_id


def get_client(ctx: Context = CurrentContext()) -> contexts.ClientScope:
    """The OAuth client the call's token was issued to, with its cap; on a server without
    sign-in, the one local caller, held to the server's cap alone.
    """
    token = get_access_token()
    if token is None:
        _refuse_lost_sign_in(ctx)
        return get_jobs(ctx).client(None)
    return get_jobs(ctx).client(token.client_id)


def get_caller(ctx: Context) -> str | None:
    """The grant of the sign-in that calls (its token's subject); None on a server without
    sign-in.
    """
    token = get_access_token()
    if token is not None:
        return token.subject
    _refuse_lost_sign_in(ctx)
    return None


def _refuse_lost_sign_in(ctx: Context) -> None:
    """Refuses a call without a token on a server with sign-in, rather than run it under the
    scope of a server without.
    """
    if ctx.fastmcp.auth is not None:
        raise ToolError(
            "This call has lost the sign-in that made it, so it did not run. Call the tool again."
        )
