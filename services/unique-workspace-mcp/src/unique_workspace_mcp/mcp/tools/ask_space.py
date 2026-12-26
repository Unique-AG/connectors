import asyncio
from datetime import timedelta
from functools import partial
from typing import Annotated

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_space_settings
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.spaces import ChatId
from unique_workspace_mcp.mcp.inputs.spaces import SpaceId
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Ask a Unique Space",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True),
    task=TaskConfig(mode="optional", poll_interval=timedelta(seconds=3)),
)
@trace_arguments("space_id", "chat_id")
async def ask_space(
    *,
    space_id: SpaceId,
    message: Annotated[
        str,
        Field(
            min_length=1,
            max_length=100_000,
            description="What to ask, with everything the space needs to know: it sees nothing of "
            "this conversation.",
        ),
    ],
    chat_id: Annotated[
        ChatId | None,
        Field(description="The chat_id of an earlier reply, to go on in that conversation."),
    ] = None,
    upstream: Upstream = Depends(get_upstream),
    settings: contexts.SpaceSettings = Depends(get_space_settings),
    ctx: Context = CurrentContext(),
) -> contexts.SpaceReply:
    """Ask any Unique space as a subagent: it works on the message with its own tools and knowledge,
    as the signed-in user, and answers.

    Prefer the space's own `ask_…` tool when there is one; this one reaches every space of
    list_spaces. It can take minutes. When status is `running`, call get_space_answer with the
    chat_id and message_id until it is `done`; never ask the same question again meanwhile.
    """
    with told_to_the_client():
        question = await contexts.ask(
            upstream, space_id=space_id, message=message, chat_id=chat_id, settings=settings
        )
        try:
            return await contexts.wait_for_answer(
                upstream,
                question.chat_id,
                question.message_id,
                seconds=(
                    settings.max_run_seconds if ctx.is_background_task else settings.wait_seconds
                ),
                poll_seconds=settings.poll_seconds,
                on_progress=partial(_report, ctx, question=question),
            )
        except asyncio.CancelledError:
            # Nobody is left to read the answer, so the space must not go on working on it.
            await contexts.stop(upstream, question)
            raise


async def _report(ctx: Context, waited: int, note: str, *, question: contexts.Question) -> None:
    if ctx.is_background_task:
        # A restart loses the task, but get_space_answer still finds the answer by these.
        note = f"{note} [chat_id: {question.chat_id}, message_id: {question.message_id}]"
    await ctx.report_progress(waited, message=note)
