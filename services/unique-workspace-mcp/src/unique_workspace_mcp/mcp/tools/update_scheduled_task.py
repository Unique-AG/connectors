from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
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
from unique_workspace_mcp.mcp.inputs.schedules import TaskId
from unique_workspace_mcp.mcp.inputs.schedules import TaskName
from unique_workspace_mcp.mcp.inputs.schedules import Timezone
from unique_workspace_mcp.mcp.inputs.spaces import ChatId
from unique_workspace_mcp.mcp.inputs.spaces import SpaceId
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import Upstream


@tool(
    title="Change, Pause or Resume a Scheduled Task",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True),
)
async def update_scheduled_task(
    *,
    task_id: TaskId,
    enabled: Annotated[
        bool | None, Field(description="False pauses the task, true resumes it.")
    ] = None,
    name: TaskName | None = None,
    space_id: SpaceId | None = None,
    prompt: Prompt | None = None,
    cron: Cron | None = None,
    timezone: Timezone | None = None,
    chat_id: Annotated[
        ChatId | None, Field(description="A chat of the task's space every run goes on in.")
    ] = None,
    new_chat_each_run: Annotated[
        bool, Field(description="True stops going on in one chat: each run opens a new one.")
    ] = False,
    upstream: Upstream = Depends(get_upstream),
    user: UniqueUser = Depends(get_user),
    directory: contexts.SpaceDirectory = Depends(get_spaces),
) -> contexts.ScheduledTask:
    """Pause, resume or change a scheduled task. What you leave out stays as it is.

    To pause, pass `enabled: false` alone. `cron` and `timezone` go together. Get the user's yes
    for anything that makes it run more often or do something else.
    """
    if (cron is None) != (timezone is None):
        raise ToolError("Give cron and timezone together: the times mean nothing without the zone.")
    if new_chat_each_run and chat_id is not None:
        raise ToolError("Give either chat_id or new_chat_each_run.")
    given = {
        "enabled": enabled,
        "name": name,
        "assistantId": space_id,
        "prompt": prompt,
        "cronExpression": cron,
        "timezone": timezone,
        "chatId": chat_id,
    }
    changes = {field: value for field, value in given.items() if value is not None}
    if new_chat_each_run:
        changes |= {"chatId": None}
    if not changes:
        raise ToolError("Say what to change.")
    with told_to_the_client():
        if space_id is not None:
            await require_space(directory, upstream, user=user, space_id=space_id)
        return await contexts.change_scheduled_task(upstream, task_id, changes)
