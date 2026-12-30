from datetime import timedelta

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_types import ToolAnnotations

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_client
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.network import NetworkId
from referrals_mcp.mcp.inputs.person import LeadIdOrName
from referrals_mcp.mcp.jobs import refunded_when_failed
from referrals_mcp.mcp.jobs import start_job


@tool(
    title="Research a Lead Further",
    # The space adds the research to the lead's row on file.
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
    ),
    # No view, as research_network has none.
    task=TaskConfig(mode="optional", poll_interval=timedelta(seconds=10)),
)
async def research_lead(
    *,
    network_id: NetworkId,
    lead: LeadIdOrName,
    jobs: contexts.Jobs = Depends(get_jobs),
    client: contexts.ClientScope = Depends(get_client),
    ctx: Context = CurrentContext(),
) -> contexts.JobStatus:
    """Research one lead of a network further: who they are, their wealth, the tie to the client
    and the checks, each answer with its sources.

    Use it, not a web search, when the user asks for more on one person of a network, e.g.
    "Tell me more about Ben Example" or "Look into Ben Example's company sale": network_id is
    the network result's, and lead is the person's id from its leads (get_network_people lists
    the rest), or the name the user gave. The research covers everything still open about them;
    what the user wants to know you answer from the result. As soon as the call comes back, as a
    background task or with a job_id, call show_progress once with `research_lead`, the same
    arguments and the task's `taskId` or the job_id, copied exactly as the call gave it; never
    make one up.
    With a background task, then end your turn; with a job_id, call get_job until status is
    `done`. Once it is done, answer the user from the result, then call show_network with
    network_id and the lead's id as the last step.

    When as many researches run as the server allows, the call is refused rather than queued,
    with when the oldest of them started; a research takes 30 minutes to 2 hours. Tell the user,
    and let them say when to try again.
    """
    async with refunded_when_failed("research_lead", ctx):
        try:
            network = jobs.network(network_id, client=client)
        except contexts.UnknownJobError as error:
            raise ToolError(str(error)) from None
        request = contexts.ResearchLead(network=network, lead=lead)
        return await start_job(jobs, request, ctx)
