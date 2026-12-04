"""`delete_opportunity` input: the opportunity id. Delete is permanent."""

from pydantic import BaseModel, Field

from backstop_mcp.features.confirm_hard_delete import CONFIRMS_BEFORE_DELETING, REFUSE_BULK_DELETE
from backstop_mcp.models import NonEmptyStr

__all__ = [
    "DELETE_OPPORTUNITY_INPUT_DESCRIPTION",
    "DeleteOpportunityInput",
]

DELETE_OPPORTUNITY_INPUT_DESCRIPTION = (
    "Required. The opportunity to hard-delete. Needs `opportunity_id` from "
    + "`search_opportunities`, `get_opportunities`, `get_opportunities_by_ids`, or a "
    + "create result. Never invent an id. Deletion is "
    + "permanent: Backstop has no recycle bin. "
    + CONFIRMS_BEFORE_DELETING
    + " "
    + REFUSE_BULK_DELETE
)


class DeleteOpportunityInput(BaseModel):
    """Hard-delete a CRM opportunity."""

    opportunity_id: NonEmptyStr = Field(
        description=(
            "Required. Backstop opportunity id from `search_opportunities`, "
            "`get_opportunities`, `get_opportunities_by_ids`, or a create result. "
            "Never invent or guess."
        )
    )
