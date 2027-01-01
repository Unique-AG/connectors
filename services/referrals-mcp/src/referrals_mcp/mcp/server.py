# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

import asyncio
from collections.abc import AsyncGenerator, Callable, Coroutine, Mapping
from contextlib import AbstractAsyncContextManager
from contextlib import asynccontextmanager
from contextlib import suppress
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
from referrals_mcp.mcp.progress import ProgressBoard
from referrals_mcp.persistence import Persistence
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Researches the referral network and the news around a person in public sources, each finding "
    "with its source. Its users are relationship managers at banks and wealth managers doing "
    "business development by referral: starting from a person the user names, usually one of their "
    "own clients, research_network finds the people that person knows through business, ventures, "
    "studies and events, whom the client could introduce the user to, and screens each of them for "
    "PEP status, adverse news, domicile and fit before it ranks them. Family members are listed, "
    "never ranked as leads. research_news finds what has happened lately to the person and at "
    "their companies, boards and foundations, above all what may bring them money or move it. "
    "Everything comes from public web pages and public registers, every finding cites its source, "
    "nothing contacts anyone, and the results are a research aid the user checks before acting on "
    "them. Use these tools, not a web search, whenever the user asks about a person's network, who "
    "they know or the referral leads around them (research_network), wants more on one lead of a "
    "network (research_lead), or asks what is new with a person (research_news). They search the "
    "web themselves, identify the person and tell namesakes apart, and the network tools check "
    "every lead for public office (PEP), so call them straight away with the name and place the "
    "user gave rather than looking the person up first. 'Research the network of Jane Smith in "
    "Zurich' is research_network for Jane Smith in Zurich. When the user names no place, ask them "
    "for one. A research runs for minutes or hours. As soon as one of the three comes back, as a "
    "background task or with a job_id, call show_progress once with that tool's name, the same "
    "arguments and the task's id or the job_id, so the user sees it run. Then, with a background "
    "task, end your turn: the result comes when the task ends. With a job_id, keep calling get_job "
    "until the result is done, without stopping or asking the user whether to continue. Once the "
    "result is done, answer the user from it first, then, as the last step, when it has a "
    "network_id, call show_network with it to show the network as a map. Never draw a network "
    "yourself, in an artifact, a diagram, code or any other way. get_network_people gives a "
    "network's people, best first, and get_lead_details one lead with their sources."
)


def create_server(
    upstream: UpstreamSettings,
    *,
    open_persistence: Callable[[], AbstractAsyncContextManager[Persistence]],
    jobs: JobSettings,
    network: NetworkSettings,
    auth: AuthProvider | None,
    handle_key: bytes,
    client_caps: Mapping[str, int],
    transport: httpx2.AsyncBaseTransport | None = None,
    sweep: Callable[[Jobs], Coroutine[object, object, None]] = Jobs.sweep_periodically,
) -> FastMCP:
    """`open_persistence` opens every store, so the tests can open their own. `client_caps` holds
    each OAuth client's cap on running researches, by client id. `sweep` runs in the background
    while the server serves, so the tests can sweep when they choose instead.
    """

    @asynccontextmanager
    async def lifespan(_server: FastMCP) -> AsyncGenerator[dict[str, object]]:
        async with (
            open_persistence() as persistence,
            open_upstream(upstream, transport) as upstreams,
        ):
            running = Jobs(
                upstreams=upstreams,
                client_caps=client_caps,
                store=persistence.job_store,
                settings=jobs,
                handles=Handles(
                    handle_key,
                    business_days=jobs.keep_results_business_days,
                    timezone=jobs.results_timezone,
                ),
                network=network,
            )
            sweeping = asyncio.create_task(sweep(running))
            try:
                yield {"jobs": running, "progress": ProgressBoard()}
            finally:
                _ = sweeping.cancel()
                with suppress(asyncio.CancelledError):
                    await sweeping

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
    # A research task holds its worker slot for its whole run, so the slots the leases allow fill
    # up when the server's cap does. With 4 pool users at 2 jobs each, the cap is 8: while 8
    # researches run, a 9th task with only 8 slots would wait in the queue, unseen, for up to a
    # run's length, then start, while a direct call is refused at once. 4 spare slots let that 9th
    # task start, find no lease and end straight away with the same refusal and retry time.
    mcp.add_extension(
        TasksExtension(
            url="memory://",
            execution_ttl=timedelta(seconds=network.max_run_seconds + 3600),
            concurrency=jobs.max_running_jobs(len(upstream.user_ids)) + 4,
        )
    )
    mount_ops_routes(mcp)
    validate_trace_declarations()
    return mcp
