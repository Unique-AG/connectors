"""`delete_organization`: hard-delete one organization after removing contact-locations."""

from typing import Annotated

from fastmcp import Context
from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp.types import InputRequiredResult, ToolAnnotations
from mcp_elicitation import ASKS_CONFIRMATION, Elicitation, needs_answer
from mcp_observability import trace_arguments
from pydantic import Field

from backstop_mcp.dependencies import get_elicitation
from backstop_mcp.features.confirm_hard_delete import confirm_hard_delete
from backstop_mcp.features.org_people_writes import (
    DELETE_ORGANIZATION_INPUT_DESCRIPTION,
    DeletedOrganizationResponse,
    DeleteOrganizationInput,
    DeleteOrganizationResponse,
    DeletePartyWithLocationsCommand,
    get_delete_party_with_locations_command_factory,
)
from backstop_mcp.features.party_resolver import (
    ResolvePartyQuery,
    get_resolve_party_query_factory,
    unresolved_party_response,
)
from backstop_mcp.features.resolution import Resolved
from backstop_mcp.models import published_output_schema

_COLLECTION = "organizations"


@tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=False,
        open_world_hint=False,
    ),
    meta=ASKS_CONFIRMATION,
    output_schema=published_output_schema(DeleteOrganizationResponse),
)
@trace_arguments("organization.search_type", "organization.party_id")
async def delete_organization(
    ctx: Context,
    organization: Annotated[
        DeleteOrganizationInput, Field(description=DELETE_ORGANIZATION_INPUT_DESCRIPTION)
    ],
    resolve_party_query: ResolvePartyQuery = Depends(get_resolve_party_query_factory),
    delete_party_with_locations_command: DeletePartyWithLocationsCommand = Depends(
        get_delete_party_with_locations_command_factory
    ),
    elicitation: Elicitation = Depends(get_elicitation),
) -> DeleteOrganizationResponse | InputRequiredResult:
    """Permanently delete one CRM organization and its locations.

    Needs a trusted `party_id` (`search_type` defaults to organizations). Never invent
    an id. Deletion is permanent: Backstop has no recycle bin. Locations are removed first.
    Refuse bulk wipes, "all test records", and any search-then-delete sweep.

    This tool reads the organization first and asks the user to confirm before deleting.
    When the client cannot ask, nothing is deleted.

    Call like: {"organization": {"search_type": "organizations",
    "party_id": "<id from get_organization>"}}
    """
    result = await resolve_party_query.run(
        search_type=organization.search_type,
        party_id=organization.party_id,
    )
    if not isinstance(result, Resolved):
        return unresolved_party_response(result)
    party = result.value

    answer = await confirm_hard_delete(
        ctx,
        elicitation,
        lambda: delete_party_with_locations_command.preview(
            collection=_COLLECTION, party_id=party.id
        ),
        record="organization",
    )
    if needs_answer(answer):
        return answer
    deleted_location_ids = await delete_party_with_locations_command.run(
        collection=_COLLECTION, party_id=party.id
    )
    return DeletedOrganizationResponse(
        id=party.id,
        resource_type=_COLLECTION,
        deleted_location_ids=deleted_location_ids,
    )
