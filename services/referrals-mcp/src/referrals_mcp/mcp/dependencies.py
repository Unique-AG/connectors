# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_access_token

from referrals_mcp.contexts import Jobs
from referrals_mcp.mcp.progress import ProgressBoard


def get_jobs(ctx: Context = CurrentContext()) -> Jobs:
    return cast(Jobs, ctx.lifespan_context["jobs"])


def get_board(ctx: Context = CurrentContext()) -> ProgressBoard:
    return cast(ProgressBoard, ctx.lifespan_context["progress"])


def get_caller(ctx: Context) -> str | None:
    """The grant of the sign-in that calls (its token's subject); None on a server without
    sign-in, which a server with sign-in refuses rather than run under the shared scope.
    """
    token = get_access_token()
    if token is not None:
        return token.subject
    if ctx.fastmcp.auth is not None:
        raise ToolError(
            "This call has lost the sign-in that made it, so it did not run. Call the tool again."
        )
    return None
