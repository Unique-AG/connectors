from fastmcp.dependencies import CurrentContext
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.tools import tool
from mcp_types import ToolAnnotations

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import credits_left


# Listed only by a server that charges credits.
@tool(
    title="Get the Credits Left",
    annotations=ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
)
async def get_credits(*, ctx: Context = CurrentContext()) -> contexts.CreditsLeft:
    """Get how many credits are left and where to buy more.

    Call it when the user asks about their credits, their balance or topping up. It is free, and
    works without credits. Other results already say how many are left, so do not call it after
    them.
    """
    left = await credits_left(ctx)
    if left is None:
        raise ToolError("This server does not charge credits.")
    return left
