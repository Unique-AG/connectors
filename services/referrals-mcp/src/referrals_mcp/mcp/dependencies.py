# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_access_token

from referrals_mcp.contexts import Jobs
from referrals_mcp.mcp.progress import ProgressBoard


def get_jobs(ctx: Context = CurrentContext()) -> Jobs:
    return cast(Jobs, ctx.lifespan_context["jobs"])


def get_board(ctx: Context = CurrentContext()) -> ProgressBoard:
    return cast(ProgressBoard, ctx.lifespan_context["progress"])


def get_caller() -> str | None:
    """The grant of the sign-in that calls, the subject of its token, which a background task
    keeps; None without sign-in.
    """
    token = get_access_token()
    return None if token is None else token.subject
