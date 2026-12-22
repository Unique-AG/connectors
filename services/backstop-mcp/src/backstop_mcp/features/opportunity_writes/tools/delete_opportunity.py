"""`delete_opportunity`: hard-delete one deal. Backstop has no recycle bin."""

from typing import Annotated
from urllib.parse import quote

from fastmcp import Context
from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp.types import InputRequiredResult, ToolAnnotations
from mcp_elicitation import ASKS_CONFIRMATION, Elicitation, needs_answer
from mcp_observability import trace_arguments
from pydantic import Field

from backstop_mcp.backstop_client import BackstopApiSingleResourceDocument, BackstopClient
from backstop_mcp.dependencies import get_backstop_client_for_current_caller, get_elicitation
from backstop_mcp.features.confirm_hard_delete import confirm_hard_delete
from backstop_mcp.features.opportunities import OpportunityResourceAttributes
from backstop_mcp.features.opportunity_writes import (
    DELETE_OPPORTUNITY_INPUT_DESCRIPTION,
    DeleteOpportunityCommand,
    DeleteOpportunityInput,
    DeleteOpportunityResponse,
    get_delete_opportunity_command_factory,
)
from backstop_mcp.models import published_output_schema

_Document = BackstopApiSingleResourceDocument[OpportunityResourceAttributes]
_RESOURCE_TYPE = "opportunities"


@tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=False,
        open_world_hint=False,
    ),
    meta=ASKS_CONFIRMATION,
    output_schema=published_output_schema(DeleteOpportunityResponse),
)
@trace_arguments("opportunity.opportunity_id")
async def delete_opportunity(
    ctx: Context,
    opportunity: Annotated[
        DeleteOpportunityInput, Field(description=DELETE_OPPORTUNITY_INPUT_DESCRIPTION)
    ],
    client: BackstopClient = Depends(get_backstop_client_for_current_caller),
    delete_opportunity_command: DeleteOpportunityCommand = Depends(
        get_delete_opportunity_command_factory
    ),
    elicitation: Elicitation = Depends(get_elicitation),
) -> DeleteOpportunityResponse | InputRequiredResult:
    """Permanently delete a CRM opportunity.

    Required on `opportunity`: `opportunity_id` from `search_opportunities`,
    `get_opportunities`, `get_opportunities_by_ids`, or a create result. Never invent an id.
    Deletion is permanent: Backstop has no recycle bin.
    Refuse bulk wipes, "all test records", and any search-then-delete sweep.

    This tool reads the opportunity first and asks the user to confirm before deleting.
    When the client cannot ask, nothing is deleted.

    Call like: {"opportunity": {"opportunity_id": "<id from get_opportunities>"}}
    """

    answer = await confirm_hard_delete(
        ctx,
        elicitation,
        lambda: _deletion_prompt(client=client, opportunity_id=opportunity.opportunity_id),
        record="opportunity",
    )
    if needs_answer(answer):
        return answer
    return await delete_opportunity_command.run(opportunity=opportunity)


async def _deletion_prompt(*, client: BackstopClient, opportunity_id: str) -> str:
    """Show the user the deal they are about to hard-delete."""
    path = f"/{_RESOURCE_TYPE}/{quote(opportunity_id, safe='')}"
    document = await client.get(path, schema=_Document)
    lines = [
        "Permanently delete this opportunity from Backstop? There is no recycle bin.",
        "",
        f"id: {opportunity_id}",
    ]
    name = document.data.attributes.name
    if name:
        lines.append(f"name: {name}")
    return "\n".join(lines)
