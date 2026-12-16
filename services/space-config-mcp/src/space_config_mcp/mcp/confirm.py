from collections.abc import Awaitable, Callable

from fastmcp.server.context import Context
from mcp_elicitation import confirmation_skipped
from mcp_elicitation import Confirmed
from mcp_elicitation import Elicitation
from mcp_types import InputRequiredResult

type Question = str | Callable[[], Awaitable[str]]


async def confirm_change(
    ctx: Context,
    elicitation: Elicitation,
    question: Question,
    *,
    removal: bool = False,
) -> Confirmed | InputRequiredResult:
    """Ask the user to confirm a change, or say the tool may go ahead.

    `question` is the text, or a function that builds it, so a read the text needs is made only
    when a question is going to be shown. The tool asks on every call, since its `_meta` tells MCP
    Hub to drop its own approval. Raises a `ToolError` once the user did not confirm.
    """
    message = "" if confirmation_skipped(ctx) else await _text(question)
    return await elicitation.confirm(
        ctx,
        message,
        agree="Delete it" if removal else "Apply the change",
        decline="Keep it" if removal else "Leave it as it is",
        nothing_happened="Nothing was deleted." if removal else "Nothing was changed.",
    )


async def _text(question: Question) -> str:
    return question if isinstance(question, str) else await question()
