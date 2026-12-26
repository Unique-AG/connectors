# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

import asyncio
from collections.abc import AsyncGenerator, Callable, Coroutine, Mapping
from contextlib import AbstractAsyncContextManager
from contextlib import asynccontextmanager
from contextlib import suppress
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path
from typing import ClassVar

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastmcp.server.providers import FileSystemProvider
from fastmcp_tasks import TasksExtension
import httpx2
from mcp_observability import mount_ops_routes
from mcp_observability import observability_mcp_middleware
from mcp_observability import validate_trace_declarations
from pydantic import BaseModel
from pydantic import ConfigDict

from referrals_mcp.contexts import AccountKeys
from referrals_mcp.contexts import Credits
from referrals_mcp.contexts import CreditSettings
from referrals_mcp.contexts import Handles
from referrals_mcp.contexts import Jobs
from referrals_mcp.contexts import JobSettings
from referrals_mcp.contexts import NetworkSettings
from referrals_mcp.contexts import WebSearches
from referrals_mcp.contexts import WebSearchSettings
from referrals_mcp.mcp.auth import StaticClientAuthProvider
from referrals_mcp.mcp.credits import CreditPages
from referrals_mcp.mcp.credits import CREDITS_PATH
from referrals_mcp.mcp.credits import CreditsMiddleware
from referrals_mcp.mcp.progress import ProgressBoard
from referrals_mcp.persistence import Persistence
from referrals_mcp.upstream import open_stripe
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import Stripe
from referrals_mcp.upstream import StripeSettings
from referrals_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Researches the referral network around a person in public sources, each finding with its "
    "source. Its users are relationship managers at banks and wealth managers doing business "
    "development by referral: starting from a person the user names, usually one of their own "
    "clients, research_network finds the people that person knows through business, ventures, "
    "studies and events, whom the client could introduce the user to, and screens each of them "
    "for PEP status, adverse news, domicile and fit before it ranks them. Family members are "
    "listed, never ranked as leads. Everything comes from public web pages and public registers, "
    "every finding cites its source, nothing contacts anyone, and the results are a research aid "
    "the user checks before acting on them. "
    "Use these tools, not a web search, whenever the user asks about a person's network, who "
    "they know or the referral leads around them (research_network), or wants more on one lead "
    "of a network (research_lead). They search the web themselves, identify the person, tell "
    "namesakes apart and check every lead for public office (PEP), so call them straight away "
    "with the name and place the user gave rather than looking the person up first. "
    "'Research the network of Jane Smith in Zurich' is research_network for Jane Smith in "
    "Zurich. When the user names no place, ask them for one. "
    "A research runs for minutes or hours. As soon as research_network or research_lead comes "
    "back, as a background task or with a job_id, call show_progress once with that tool's name, "
    "the same arguments and the task's id or the job_id, so the user sees it run. Then, with a "
    "background task, end your turn: the result comes when the task ends. With a job_id, keep "
    "calling get_job until the result is done, without stopping or asking the user whether to "
    "continue. "
    "Once the result is done, answer the user from it first, then, as the last step, call "
    "show_network with its network_id to show the network as a map. Never draw a network "
    "yourself, in an artifact, a diagram, code or any other way. get_network_people gives "
    "a network's people, best first, and get_lead_details one lead with their sources."
)

CREDIT_INSTRUCTIONS = (
    " Each research uses prepaid credits. End your answer to a result with one short line from its "
    "`credits`: how many it used and how many are left. When a call is refused for too few "
    "credits, end your answer with the line the refusal provides, link included."
)

WEB_SEARCH_INSTRUCTIONS = (
    " search_web searches the web for anything else, such as a company's news. Name an engine or "
    "a crawler in it only when the user asks for one."
)

WEB_SEARCH_CREDIT_INSTRUCTIONS = (
    " Each web search uses credits too, and the last line of its result says how many: report "
    "them the same way."
)


class CreditServing(BaseModel):
    """What a server that charges credits needs. `stripe_transport` stands in for Stripe in the
    tests.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    settings: CreditSettings
    stripe: StripeSettings
    # The public origin, which the page's address and the client's MCP address start with.
    base_url: str
    stripe_transport: httpx2.AsyncBaseTransport | None = None


def create_server(
    upstream: UpstreamSettings,
    *,
    open_persistence: Callable[[], AbstractAsyncContextManager[Persistence]],
    jobs: JobSettings,
    network: NetworkSettings,
    web_search: WebSearchSettings,
    auth: AuthProvider | None,
    handle_key: bytes,
    client_caps: Mapping[str, int],
    charging: CreditServing | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
    sweep: Callable[[Jobs], Coroutine[object, object, None]] = Jobs.sweep_periodically,
) -> FastMCP:
    """`open_persistence` opens every store, so the tests can open their own. `client_caps` holds
    each OAuth client's cap on running researches, by client id. Without `charging` every call is
    free and nobody signs up. `sweep` runs in the background
    while the server serves, so the tests can sweep when they choose instead.
    """
    instructions = INSTRUCTIONS
    if web_search.enabled:
        instructions += WEB_SEARCH_INSTRUCTIONS
        if charging is not None and "search_web" not in charging.settings.tool_costs:
            # Forgotten, it would let anyone who signs up search at the company's expense.
            raise RuntimeError("CREDITS_TOOL_COSTS must price search_web; 0 makes it free")
    elif charging is not None:
        charging = _without_price(charging, "search_web")
    if charging is not None:
        instructions += CREDIT_INSTRUCTIONS
        if charging.settings.tool_costs.get("search_web"):
            instructions += WEB_SEARCH_CREDIT_INSTRUCTIONS
    longest_task = timedelta(seconds=network.max_run_seconds + 3600)
    pages: CreditPages | None = None
    if charging is not None:
        assert isinstance(auth, StaticClientAuthProvider), "only signed-in clients have credits"
        pages = CreditPages(
            auth=auth,
            settings=charging.settings,
            stripe_mode=charging.stripe.mode,
            stripe_url=str(charging.stripe.api_url),
            base_url=charging.base_url,
        )

    @asynccontextmanager
    async def lifespan(server: FastMCP) -> AsyncGenerator[dict[str, object]]:
        async with (
            open_persistence() as persistence,
            open_upstream(upstream, transport) as upstreams,
            _open_credits(
                charging, persistence, server, longest_call_seconds=longest_task.total_seconds()
            ) as opened,
        ):
            if opened is not None and pages is not None:
                pages.serve(*opened)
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
                self_registered_cap=0
                if charging is None
                else charging.settings.self_registered_max_running_jobs,
            )
            sweeping = asyncio.create_task(sweep(running))
            try:
                yield {
                    "jobs": running,
                    # A search belongs to no job and keeps nothing in a user's files, so the
                    # pool's first user runs them all.
                    "searches": WebSearches(
                        upstream=upstreams.of(upstreams.pool[0]),
                        max_running_per_client=web_search.max_running_per_client,
                    ),
                    "progress": ProgressBoard(),
                    "credits": None if opened is None else opened[0],
                }
            finally:
                _ = sweeping.cancel()
                with suppress(asyncio.CancelledError):
                    await sweeping

    mcp = FastMCP(
        name="Referrals MCP",
        version=version("referrals-mcp"),
        instructions=instructions,
        # Only a ToolError's message reaches the client; any other error shows the tool's name.
        mask_error_details=True,
        # Replaces FastMCP's per-call log lines, which can quote the input.
        middleware=[
            *observability_mcp_middleware(),
            *([] if charging is None else [CreditsMiddleware()]),
        ],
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
            execution_ttl=longest_task,
            concurrency=jobs.max_running_jobs(len(upstream.user_ids)) + 4,
        )
    )
    mount_ops_routes(mcp)
    if not web_search.enabled:
        _ = mcp.disable(names={"search_web"})
    if pages is None:
        _ = mcp.disable(names={"get_credits"})
    else:
        pages.mount(mcp)
    validate_trace_declarations()
    return mcp


def _without_price(charging: CreditServing, tool: str) -> CreditServing:
    """So the credits page lists no price for a tool the server does not offer."""
    costs = {name: cost for name, cost in charging.settings.tool_costs.items() if name != tool}
    settings = charging.settings.model_copy(update={"tool_costs": costs})
    return charging.model_copy(update={"settings": settings})


@asynccontextmanager
async def _open_credits(
    serving: CreditServing | None,
    persistence: Persistence,
    server: FastMCP,
    *,
    longest_call_seconds: float,
) -> AsyncGenerator[tuple[Credits, Stripe] | None]:
    if serving is None:
        yield None
        return
    settings = serving.settings
    assert settings.account_key is not None, "CreditSettings checks that it is set when enabled"
    for tool in settings.tool_costs:
        # A misspelt tool would be free.
        if await server.get_tool(tool) is None:
            raise RuntimeError(f"CREDITS_TOOL_COSTS names no tool of this server: {tool}")
    async with open_stripe(serving.stripe, serving.stripe_transport) as stripe:
        account = Credits(
            store=persistence.credit_store,
            stripe=stripe,
            keys=AccountKeys(settings.account_key.get_secret_value()),
            settings=settings,
            page_url=f"{serving.base_url}{CREDITS_PATH}",
            longest_call_seconds=longest_call_seconds,
        )
        settling = asyncio.create_task(account.settle_periodically())
        try:
            yield account, stripe
        finally:
            _ = settling.cancel()
            with suppress(asyncio.CancelledError):
                await settling
            await account.finish()
