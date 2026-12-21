from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_client
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.network import LeadId
from referrals_mcp.mcp.inputs.network import NetworkId


@tool(
    title="Get a Lead's Details",
    annotations=ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
)
async def get_lead_details(
    *,
    network_id: NetworkId,
    lead_id: LeadId,
    jobs: contexts.Jobs = Depends(get_jobs),
    client: contexts.ClientScope = Depends(get_client),
) -> contexts.Lead:
    """Get one person of a researched network in full: their scores and what each rests on,
    the checks, the money event, and the sources their row rests on.

    Call it when the user asks where a fact about a lead comes from, or for everything on file
    about one lead. It reads what the research found; research_lead researches the lead
    further.
    """
    try:
        return await jobs.lead_details(network_id, lead_id, client=client)
    except (contexts.JobFailedError, contexts.UnknownJobError) as error:
        raise ToolError(str(error)) from None
