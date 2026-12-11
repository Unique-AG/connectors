# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastmcp.server.providers import FileSystemProvider
import httpx2
from mcp_observability import mount_ops_routes
from mcp_observability import observability_mcp_middleware
from mcp_observability import validate_trace_declarations

from public_sources_mcp.contexts import ReportJobs
from public_sources_mcp.contexts import ReportSettings
from public_sources_mcp.upstream import open_upstream
from public_sources_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Researches a named person in public sources and returns a due-diligence report with its "
    "sources. Use research_person when the user asks to research, check or screen someone, "
    "e.g. 'Research Jane Smith from Zurich, Switzerland'. Keep calling it with the job_id until "
    "the report is done, without stopping or asking the user whether to continue."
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
        name="Public Sources MCP",
        version=version("public-sources-mcp"),
        instructions=INSTRUCTIONS,
        # An unexpected error, such as a database error with its SQL, reaches the client as the
        # tool's name alone. A ToolError still reaches it as raised.
        mask_error_details=True,
        # Outermost: the caller's access token redacted from every line, one line per tool call,
        # which replaces FastMCP's per-call lines that can quote the input, and the call metrics.
        middleware=observability_mcp_middleware(),
        lifespan=lifespan,
        auth=auth,
    )
    tools = FileSystemProvider(Path(__file__).parent / "tools")
    assert not tools.failed_files, f"tool files failed to load: {dict(tools.failed_files)}"
    mcp.add_provider(tools)
    mount_ops_routes(mcp)
    validate_trace_declarations()
    return mcp
