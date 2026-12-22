# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_access_token

from referrals_mcp import contexts
from referrals_mcp.contexts import Jobs
from referrals_mcp.mcp.progress import ProgressBoard


def get_jobs(ctx: Context = CurrentContext()) -> Jobs:
    return cast(Jobs, ctx.lifespan_context["jobs"])


def get_board(ctx: Context = CurrentContext()) -> ProgressBoard:
    return cast(ProgressBoard, ctx.lifespan_context["progress"])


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
