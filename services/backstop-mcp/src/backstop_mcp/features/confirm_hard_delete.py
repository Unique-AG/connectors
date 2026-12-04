"""What every hard-delete tool shares: the refusal rule and the one confirmation it asks."""

from collections.abc import Awaitable, Callable

from fastmcp import Context
from mcp.types import InputRequiredResult
from mcp_elicitation import Confirmed, Elicitation, confirmation_skipped

REFUSE_BULK_DELETE = (
    'Refuse bulk wipes, "all test records", and any search-then-delete sweep. '
    + "Delete only one named record with a trusted id."
)

CONFIRMS_BEFORE_DELETING = (
    "The tool reads the record and asks the user to confirm. When the client cannot ask, "
    + "nothing is deleted."
)


async def confirm_hard_delete(
    ctx: Context,
    elicitation: Elicitation,
    build_prompt: Callable[[], Awaitable[str]],
    *,
    record: str,
) -> Confirmed | InputRequiredResult:
    """Ask the user to confirm deleting `record`, such as "opportunity".

    Returns `Confirmed` when they agree, or `Confirmed(skipped=True)` when the call carries
    skip-confirmation. Returns `InputRequiredResult` when a 2026-07-28 client has to show the
    form first. Raises `NotConfirmedError` otherwise. `build_prompt` reads the record, so it
    runs only when someone may see the prompt.
    """
    prompt = (
        f"Permanently delete this {record}?" if confirmation_skipped(ctx) else await build_prompt()
    )
    return await elicitation.confirm(
        ctx,
        prompt,
        agree="Delete permanently",
        decline="Keep it",
        nothing_happened=f"The {record} was not deleted.",
    )
