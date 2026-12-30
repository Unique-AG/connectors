from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_client
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.network import NetworkId
from referrals_mcp.mcp.inputs.network import RecordsLimit
from referrals_mcp.mcp.inputs.network import RecordsOffset


@tool(
    title="Get the Research Behind a Network",
    annotations=ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
    # Sent once, as text, as get_network_people sends its people.
    output_schema=None,
)
async def get_research_records(
    *,
    network_id: NetworkId,
    offset: RecordsOffset = 0,
    limit: RecordsLimit = 20,
    jobs: contexts.Jobs = Depends(get_jobs),
    client: contexts.ClientScope = Depends(get_client),
) -> ToolResult:
    """Get the research behind a network as raw records, unranked and unscored: every finding with
    its quote and source, every search sent, and what was looked for and not found.

    Only for a program that keeps the research in a system of its own and judges it there, such
    as Remy at a bank. Do not call it to answer the user: the network result,
    get_network_people and get_lead_details hold what a reader needs.

    Returns JSON: `total` records, `records`, and `next_offset` when more follow.
    """
    try:
        records = await jobs.research_records(network_id, client=client, offset=offset, limit=limit)
    except (contexts.JobFailedError, contexts.UnknownJobError) as error:
        raise ToolError(str(error)) from None
    return ToolResult(content=records.model_dump_json(exclude_none=True))
