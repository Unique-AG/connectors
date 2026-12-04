"""What every hard-delete tool shares: the refusal rule and the one confirmation it asks."""

from fastmcp import Context
from mcp.types import InputRequiredResult
from mcp_elicitation import Confirmed, Elicitation

REFUSE_BULK_DELETE = (
    'Refuse bulk wipes, "all test records", and any search-then-delete sweep. '
    + "Delete only one named record with a trusted id."
)

CONFIRMS_BEFORE_DELETING = (
    "The tool reads the record and asks the user to confirm. When the client cannot ask, "
    + "nothing is deleted."
)


async def confirm_hard_delete(
    ctx: Context, elicitation: Elicitation, prompt: str, *, record: str
) -> Confirmed | InputRequiredResult:
    """Ask the user to confirm `prompt`. Raises `NotConfirmedError` unless they agree.

    `record` names what is deleted, such as "opportunity", for the refusal the model gets.
    """
    return await elicitation.confirm(
        ctx,
        prompt,
        agree="Delete permanently",
        decline="Keep it",
        nothing_happened=f"The {record} was not deleted.",
    )
