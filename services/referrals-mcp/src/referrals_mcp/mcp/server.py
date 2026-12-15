# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta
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

from referrals_mcp.contexts import Handles
from referrals_mcp.contexts import Jobs
from referrals_mcp.contexts import JobSettings
from referrals_mcp.contexts import NetworkSettings
from referrals_mcp.contexts import ReportSettings
from referrals_mcp.mcp.jobs import RememberShowsApps
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Researches people and their networks in public sources, each finding with its source. "
    "Use these tools, not a web search, whenever the user asks to research, look up, check, "
    "screen or vet a named person (research_person), asks about a person's network, who they "
    "know or the referral leads around them (research_network), wants a network researched "
    "before (get_network), or wants more on one lead of it (research_lead). They search the web "
    "themselves, so do not search the web before them or beside them. 'Research Jane Smith from "
    "Zurich' is research_person with first_name Jane, last_name Smith and location Zurich; "
    "'Research the network of Jane Smith in Zurich' is research_network for the same person. "
    "When the user names no place, ask them for one. Each runs for minutes or hours: unless the "
    "client runs the tool as an MCP task, keep calling get_job with the job_id until the result "
    "is done, without stopping or asking the user whether to continue. A network result with a "
    "map_id can be shown to the user as a map with show_network."
)


def create_server(
    upstream: UpstreamSettings,
    *,
    jobs: JobSettings,
    reports: ReportSettings,
    network: NetworkSettings,
    auth: AuthProvider | None,
    handle_key: bytes,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> FastMCP:
    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncGenerator[dict[str, object]]:
        async with open_upstream(upstream, transport) as upstream_resource:
            yield {
                "jobs": Jobs(
                    upstream=upstream_resource,
                    settings=jobs,
                    handles=Handles(handle_key),
                    reports=reports,
                    network=network,
                )
            }

    mcp = FastMCP(
        name="Referrals MCP",
        version=version("referrals-mcp"),
        instructions=INSTRUCTIONS,
        # Only a ToolError's message reaches the client; any other error shows the tool's name.
        mask_error_details=True,
        # Replaces FastMCP's per-call log lines, which can quote the input.
        middleware=[*observability_mcp_middleware(), RememberShowsApps()],
        lifespan=lifespan,
        auth=auth,
    )
    tools = FileSystemProvider(Path(__file__).parent / "tools")
    assert not tools.failed_files, f"tool files failed to load: {dict(tools.failed_files)}"
    mcp.add_provider(tools)
    # In memory: a restart loses the tasks, while a job id outlives it. A task's result is kept for
    # `execution_ttl` after it ends, and the 15-minute default is shorter than a run, so it is
    # kept for the longest run and an hour more.
    longest_run = max(reports.max_run_seconds, network.max_run_seconds)
    mcp.add_extension(
        TasksExtension(url="memory://", execution_ttl=timedelta(seconds=longest_run + 3600))
    )
    mount_ops_routes(mcp)
    validate_trace_declarations()
    return mcp
