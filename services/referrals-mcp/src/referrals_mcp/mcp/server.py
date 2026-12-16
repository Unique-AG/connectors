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
from referrals_mcp.mcp.progress import ProgressBoard
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Researches people and their networks in public sources, each finding with its source. "
    "Its users are relationship managers at banks and wealth managers, and it covers two parts "
    "of their work. research_person is the public-source due diligence a bank runs on a person "
    "it deals with or may deal with: identity and roles, PEP status, sanctions, adverse media "
    "and whether their wealth is coherent with their career. research_network is business "
    "development by referral: starting from a person the user names, usually one of their own "
    "clients, it finds the people that person knows through business, ventures, studies and "
    "events, whom the client could introduce the user to, and screens each of them for PEP "
    "status, adverse news, domicile and fit before it ranks them. Family members are listed, "
    "never ranked as leads. Everything comes from public web pages and public registers, every "
    "finding cites its source, nothing contacts anyone, and the results are a research aid the "
    "user checks before acting on them. "
    "Use these tools, not a web search, whenever the user asks to research, look up, check, "
    "screen or vet a named person (research_person), asks about a person's network, who they "
    "know or the referral leads around them (research_network), wants a network researched "
    "before (get_network), or wants more on one lead of it (research_lead). They search the web "
    "themselves, so do not search the web before them or beside them. They also identify the "
    "person, tell namesakes apart and check for public office (PEP) themselves: research_person "
    "reports whether the person holds or held a public office, and research_network checks "
    "every lead for one and rules out a lead who holds or held one. So call them straight away "
    "with the name and place the user gave rather than looking the person up first. "
    "'Research Jane Smith from Zurich' is research_person with first_name Jane, last_name "
    "Smith and location Zurich; 'Research the network of Jane Smith in Zurich' is "
    "research_network for the same person. "
    "When the user names no place, ask them for one. Each runs for minutes or hours. When the "
    "client runs one as a background task, call show_progress as soon as the call comes back as "
    "a task, before its result, with that tool's name and the same arguments, so the user sees "
    "it run, then end your turn: the result comes when the task ends. Never call show_progress "
    "after the result. Otherwise keep calling get_job with the job_id until the result is "
    "done, without stopping or asking the user whether to continue. To show a network as a "
    "map, graph or picture, call show_network with the result's map_id: never draw a network "
    "yourself, in an artifact, a diagram, code or any other way."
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
                ),
                "progress": ProgressBoard(),
            }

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
