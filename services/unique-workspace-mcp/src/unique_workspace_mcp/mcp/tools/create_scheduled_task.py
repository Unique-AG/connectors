from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_spaces
from unique_workspace_mcp.mcp.dependencies import get_upstream
from unique_workspace_mcp.mcp.dependencies import get_user
from unique_workspace_mcp.mcp.dependencies import require_space
from unique_workspace_mcp.mcp.errors import told_to_the_client
from unique_workspace_mcp.mcp.inputs.schedules import Cron
from unique_workspace_mcp.mcp.inputs.schedules import Prompt
from unique_workspace_mcp.mcp.inputs.schedules import TaskName
from unique_workspace_mcp.mcp.inputs.schedules import Timezone
from unique_workspace_mcp.mcp.inputs.spaces import ChatId
from unique_workspace_mcp.mcp.inputs.spaces import SpaceId
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Create a Scheduled Task",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True),
)
async def create_scheduled_task(
    *,
    name: TaskName,
    space_id: SpaceId,
    prompt: Prompt,
    cron: Cron,
    timezone: Timezone,
    chat_id: Annotated[
        ChatId | None,
        Field(description="A chat of that space every run goes on in. Left out, each opens one."),
    ] = None,
    enabled: Annotated[bool, Field(description="False creates it paused.")] = True,
    upstream: Upstream = Depends(get_upstream),
    user: UniqueUser = Depends(get_user),
    directory: contexts.SpaceDirectory = Depends(get_spaces),
) -> contexts.ScheduledTask:
    """Have a Unique space work on a prompt again and again, at set times, as the signed-in user.

    It runs in Unique, also while this client is closed, until it is paused or deleted, and each
    run costs tokens. Before you call this, tell the user the space, the times and the prompt, and
    get their yes. Read the skill `unique-schedules` first.
    """
    with told_to_the_client():
        await require_space(directory, upstream, user=user, space_id=space_id)
        details = {
            "name": name,
            "assistantId": space_id,
            "prompt": prompt,
            "cronExpression": cron,
            "timezone": timezone,
            "enabled": enabled,
        }
        if chat_id is not None:
            details["chatId"] = chat_id
        return await contexts.create_scheduled_task(upstream, details)
