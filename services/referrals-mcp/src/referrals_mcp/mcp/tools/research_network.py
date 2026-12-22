from datetime import timedelta
from typing import Annotated

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_types import ToolAnnotations
from pydantic import Field

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.person import client_of
from referrals_mcp.mcp.inputs.person import OneLine
from referrals_mcp.mcp.inputs.person import Person
from referrals_mcp.mcp.jobs import refunded_when_failed
from referrals_mcp.mcp.jobs import start_job


@tool(
    title="Research a Person's Network",
    # The space keeps the result, which the network tools and research_lead read later.
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
    ),
    # No view: a host may run a tool that names one only as an ordinary call, never as a task, so
    # show_progress opens the progress instead. A host may poll a long job every 10 to 30 s.
    task=TaskConfig(mode="optional", poll_interval=timedelta(seconds=10)),
)
async def research_network(
    *,
    person: Person,
    coverage: Annotated[
        tuple[OneLine, ...],
        Field(
            max_length=20,
            description='The countries a lead must live in, e.g. `["Switzerland"]`. Leave it '
            "empty to keep every country.",
        ),
    ] = (),
    leads: Annotated[
        int | None,
        Field(ge=1, le=100, description="How many leads to research. 30 when left out."),
    ] = None,
    minutes: Annotated[
        int | None,
        Field(ge=1, le=180, description="How long the research may run. 120 when left out."),
    ] = None,
    jobs: contexts.Jobs = Depends(get_jobs),
    ctx: Context = CurrentContext(),
) -> contexts.JobStatus:
    """Research a person's network for referral introductions: find out who they are, then
    research the people they know through business, ventures, studies and events, whom they
    could introduce the user to, ranked by wealth, warmth (how close and recent the tie is) and
    propensity, and screened for domicile, PEP status, adverse news, family office and banking.

    It is how a relationship manager at a bank or wealth manager prepares to ask a client for
    an introduction. It reads public web pages and public registers only, every lead cites its
    sources, family members are listed but never ranked as leads, and nothing contacts anyone:
    the user decides what to do with the result.

    Use it, not a web search, whenever the user asks to research or map a person's network, who
    they know, their contacts, connections or relationships, or for referral leads or
    introductions around them: it searches the web itself, tells namesakes apart, and checks
    every lead for public office (PEP), ruling out a lead who holds or held one, so call it
    straight away rather than looking the person up first. "Research the network of Jane Smith
    in Zurich" is person `{"type": "name", "first_name": "Jane", "last_name": "Smith",
    "location": "Zurich"}`; when the user names no place, ask them for one. Use
    `{"type": "id", "client_id": ...}` only with an id an earlier result gave. When the name
    fits several people the result's status is `needs_choice`: ask the user which candidate
    they mean and call again with that candidate's id.

    The research runs for up to `minutes`, two hours by default. As soon as the call comes
    back, as a background task or with a job_id, call show_progress once with
    `research_network`, the same arguments and the task's `taskId` or the job_id, copied exactly
    as the call gave it and never made up, so the user sees it run. With a background task,
    then end your turn: the result comes when the task ends. With a job_id, call get_job with
    it straight away, and keep calling until status is `done`, without asking the user whether
    to go on. Once it is done, answer the user from the result,
    then call show_network with its network_id as the last step.

    When as many researches run as the server allows, the call is refused rather than queued,
    with when the oldest of them started; a research takes 30 minutes to 2 hours. Tell the user,
    and let them say when to try again.
    """
    request = contexts.ResearchNetwork(
        client=client_of(person),
        coverage=coverage,
        leads=leads,
        minutes=minutes,
    )
    async with refunded_when_failed("research_network", ctx):
        return await start_job(jobs, request, ctx)
