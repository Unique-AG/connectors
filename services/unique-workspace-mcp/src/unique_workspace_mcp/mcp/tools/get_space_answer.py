from typing import Annotated

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_space_settings
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.spaces import ChatId
from unique_workspace_mcp.mcp.inputs.spaces import MessageId
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Get a Space's Answer",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
@trace_arguments("chat_id", "message_id")
async def get_space_answer(
    *,
    chat_id: ChatId,
    message_id: Annotated[
        MessageId | None,
        Field(
            description="The message_id the reply gave. Left out, the chat's latest message counts."
        ),
    ] = None,
    upstream: Upstream = Depends(get_upstream),
    settings: contexts.SpaceSettings = Depends(get_space_settings),
    ctx: Context = CurrentContext(),
) -> contexts.SpaceReply:
    """Wait for the answer of a space that was still running, by the ids its reply gave.

    Call it again while status is `running`. A space that stays there for long may be waiting for
    the user's approval in Unique: tell them to open the chat there.
    """

    async def on_progress(waited: int, note: str) -> None:
        await ctx.report_progress(waited, message=note)

    with told_to_the_client():
        return await contexts.wait_for_answer(
            upstream,
            chat_id,
            message_id,
            seconds=settings.wait_seconds,
            poll_seconds=settings.poll_seconds,
            on_progress=on_progress,
        )
