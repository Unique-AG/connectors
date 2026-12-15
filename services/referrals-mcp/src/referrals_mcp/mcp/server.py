# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastmcp.server.providers import FileSystemProvider
from fastmcp_tasks import TasksExtension
import httpx2
from mcp_observability import mount_ops_routes
from mcp_observability import observability_mcp_middleware
from mcp_observability import validate_trace_declarations

from referrals_mcp.contexts import ReportJobs
from referrals_mcp.contexts import ReportSettings
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Researches people in public sources and returns a due-diligence report with its sources. "
    "Use research_person, not a web search, whenever the user asks to research, look up, check, "
    "screen or vet a named person: it searches the web itself, so do not search the web before "
    "it or beside it. 'Research Jane Smith from Zurich' is first_name Jane, last_name Smith and "
    "location Zurich; when the user names no place, ask them for one. Keep calling it with the "
    "job_id until the report is done, without stopping or asking the user whether to continue."
)


def create_server(
    upstream: UpstreamSettings,
    reports: ReportSettings,
    *,
    auth: AuthProvider | None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> FastMCP:
    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncGenerator[dict[str, object]]:
        async with open_upstream(upstream, transport) as upstream_resource:
            report_jobs = ReportJobs(upstream=upstream_resource, settings=reports)
            try:
                yield {"report_jobs": report_jobs}
            finally:
                await report_jobs.close()

    mcp = FastMCP(
        name="Referrals MCP",
        version=version("referrals-mcp"),
        instructions=INSTRUCTIONS,
        # Only a ToolError's message reaches the client; any other error shows the tool's name.
        mask_error_details=True,
        # Replaces FastMCP's per-call log lines, which can quote the input.
        middleware=observability_mcp_middleware(),
        lifespan=lifespan,
        auth=auth,
    )
    tools = FileSystemProvider(Path(__file__).parent / "tools")
    assert not tools.failed_files, f"tool files failed to load: {dict(tools.failed_files)}"
    mcp.add_provider(tools)
    # In memory, like the report store: a restart loses the tasks, as it loses the job ids.
    mcp.add_extension(TasksExtension(url="memory://"))
    mount_ops_routes(mcp)
    validate_trace_declarations()
    return mcp
