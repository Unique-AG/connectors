from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_client
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.network import NetworkId
from referrals_mcp.mcp.inputs.network import PeopleLimit
from referrals_mcp.mcp.inputs.network import PeopleOffset


@tool(
    title="Get the People in a Network",
    annotations=ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
    # Sent once, as text the model and the map both read: as structured content too, a page of
    # a hundred people would pass a host's limit on a tool result, and the map get nothing.
    output_schema=None,
)
async def get_network_people(
    *,
    network_id: NetworkId,
    offset: PeopleOffset = 0,
    limit: PeopleLimit = 40,
    jobs: contexts.Jobs = Depends(get_jobs),
    client: contexts.ClientScope = Depends(get_client),
) -> ToolResult:
    """Get the people in a researched network, best first: the ranked leads by rank, then the
    people with no rank, family and the disqualified, each with their scores, checks and tie to
    the client, but without their sources. A network holds 10 to 300 people, so this returns
    `limit` of them from `offset` on.

    A network result lists only its best ranked leads. Call this when the user asks about
    someone it leaves out, about the rest of the network, or for a comparison across it; the
    counts answer how many. Do not call it to answer about the leads the result already lists.
    get_lead_details gives one person with their sources.

    Returns JSON: the client, the counts, when the network was written, `total` people,
    `people`, each in the shape of a network result's `leads`, and `next_offset` when more
    follow.
    """
    try:
        people = await jobs.network_people(network_id, client=client, offset=offset, limit=limit)
    except (contexts.JobFailedError, contexts.UnknownJobError) as error:
        raise ToolError(str(error)) from None
    return ToolResult(content=people.model_dump_json(exclude_none=True))
