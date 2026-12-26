from typing import Annotated

from fastmcp.apps.config import UI_EXTENSION_ID
from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import BaseModel
from pydantic import Field

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import credits_left
from referrals_mcp.mcp.dependencies import get_client
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.network import LeadId
from referrals_mcp.mcp.inputs.network import NetworkId
from referrals_mcp.mcp.views import tool_view_meta


class ShownNetwork(BaseModel):
    """The network the view loads, through get_network_people, and the lead it opens."""

    network_id: str = Field(description="The network shown.")
    lead_id: str | None = Field(description="The lead the map opens on, if any.")
    credits: contexts.CreditsLeft | None = Field(
        default=None, description="Null on a server that does not charge credits."
    )


@tool(
    title="Show a Network as a Map",
    annotations=ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
    output_schema=ShownNetwork.model_json_schema(),
    meta=tool_view_meta(),
)
async def show_network(
    *,
    network_id: NetworkId,
    lead_id: Annotated[
        LeadId | None,
        Field(description="A lead to open the map on, as after research_lead. Optional."),
    ] = None,
    jobs: contexts.Jobs = Depends(get_jobs),
    client: contexts.ClientScope = Depends(get_client),
    ctx: Context = CurrentContext(),
) -> ToolResult:
    """Show the user a researched network as a map: the client in the centre, the leads on
    rings by band and in slices by kind of tie, next to the ranked list. The user can pick a lead
    on it, read why they rank and their sources, and ask for more on them.

    Call it as the last step of your answer once research_network or research_lead is done,
    with the result's network_id, and the lead's id after research_lead. Call it too whenever
    the user asks to see the network, map it, draw it or picture it. It is the only way to show
    a network: never draw one yourself, in an artifact, a diagram, code or any other way. The
    map is for the user; do not list the leads again because of this call.
    """
    try:
        _ = jobs.network(network_id, client=client)
    except contexts.UnknownJobError as error:
        raise ToolError(str(error)) from None
    shown = ShownNetwork(network_id=network_id, lead_id=lead_id, credits=await credits_left(ctx))
    return ToolResult(
        # A client may show MCP Apps without declaring them, so only a
        # declaration is taken as a sign that the user sees the map.
        content=(
            "The map of the network is shown to the user. Do not draw it yourself."
            if ctx.client_supports_extension(UI_EXTENSION_ID)
            else "The map is shown to the user if this client displays MCP Apps. Do not draw the "
            "network yourself; if the user says they see no map, give them the leads as a list."
        ),
        structured_content=shown.model_dump(mode="json"),
    )
