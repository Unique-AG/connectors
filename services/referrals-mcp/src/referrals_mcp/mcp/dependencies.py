# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.server.context import Context

from referrals_mcp.contexts import Jobs
from referrals_mcp.mcp.progress import ProgressBoard


def get_jobs(ctx: Context = CurrentContext()) -> Jobs:
    return cast(Jobs, ctx.lifespan_context["jobs"])


def get_board(ctx: Context = CurrentContext()) -> ProgressBoard:
    return cast(ProgressBoard, ctx.lifespan_context["progress"])
