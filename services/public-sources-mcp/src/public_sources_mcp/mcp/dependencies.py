# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.server.context import Context

from public_sources_mcp.contexts import ReportJobs


def get_report_jobs(ctx: Context = CurrentContext()) -> ReportJobs:
    return cast(ReportJobs, ctx.lifespan_context["report_jobs"])
