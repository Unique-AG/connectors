import asyncio
from typing import cast, override

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext
from fastmcp.server.middleware import Middleware
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools import ToolResult
from fastmcp_tasks.models import CreateTaskResult
import mcp_types as mt

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import credits_left
from referrals_mcp.mcp.dependencies import get_credits
from referrals_mcp.mcp.dependencies import paying_client


class CreditsMiddleware(Middleware):
    """Charges each tool call its cost before it runs, refuses one the client has too few
    credits for, and adds a line to the result with what it used and what is left. A call that
    fails costs nothing; one the client cancels keeps its cost, since the research had begun.

    A call that runs as a background task is charged when it starts, and `refunded_when_failed`
    closes the charge from there.
    """

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        ctx = context.fastmcp_context
        charged = None if ctx is None else get_credits(ctx)
        cost = 0 if charged is None else charged.cost(context.message.name)
        if ctx is None or charged is None or cost == 0:
            return await call_next(context)
        client_id = paying_client(ctx)
        try:
            charge = await charged.spend(client_id, cost)
        except contexts.NotEnoughCreditsError as error:
            raise ToolError(str(error)) from None
        try:
            result = await call_next(context)
        except asyncio.CancelledError:
            charged.end_later(charge, give_back=False)
            raise
        except Exception:
            await charged.end(charge, give_back=True)
            raise
        # The tasks extension answers with a task, not a result, which its type leaves out.
        if not isinstance(result, ToolResult):  # pyright: ignore[reportUnnecessaryIsInstance]
            await charged.start_task(cast(CreateTaskResult, result).task_id, charge)
            return result
        await charged.end(charge, give_back=result.is_error)
        if result.is_error:
            return result
        line = f"This call used {cost:,} credits."
        if (left := await credits_left(ctx)) is not None:
            line += f" {left.left:,} credits left."
            if left.low:
                line += f" Top up at {left.top_up_url}"
        result.content = [*result.content, mt.TextContent(type="text", text=line)]
        return result
