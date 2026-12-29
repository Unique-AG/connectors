import asyncio
from collections.abc import Mapping
from datetime import datetime
from http import HTTPStatus

from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter

from unique_workspace_mcp.upstream import Deleted
from unique_workspace_mcp.upstream import ScheduledTaskInfo
from unique_workspace_mcp.upstream import ScheduledTaskInfos
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError

_FLAG = "FEATURE_FLAG_ENABLE_SCHEDULED_TASKS_UN_24104"
_TASK = TypeAdapter(ScheduledTaskInfo)
_TASKS = TypeAdapter(ScheduledTaskInfos)
_DELETED = TypeAdapter(Deleted)
_SWITCHED_OFF = "Scheduled tasks are switched off for the user's company, so it does not run."
_UNKNOWN = "This server cannot tell whether the user's company has scheduled tasks switched on."


class ScheduleError(Exception):
    """Why a scheduled task was not saved, or not found."""


async def list_scheduled_tasks(upstream: Upstream) -> list[ScheduledTask]:
    """The user's own tasks, the newest first."""
    switched_on, found = await asyncio.gather(
        _switched_on(upstream), upstream.request("GET", "/scheduled-tasks", _TASKS)
    )
    return [_shown(task, switched_on=switched_on) for task in found.data]


async def create_scheduled_task(upstream: Upstream, details: Mapping[str, object]) -> ScheduledTask:
    # Unique would save the task and then never run it.
    switched_on = await _switched_on(upstream)
    if switched_on is False:
        raise ScheduleError(f"{_SWITCHED_OFF} Nothing was saved.")
    saved = await _saved(upstream, "POST", "/scheduled-tasks", details=details)
    return _shown(saved, switched_on=switched_on)


async def change_scheduled_task(
    upstream: Upstream, task_id: str, changes: Mapping[str, object]
) -> ScheduledTask:
    """Changes only the fields given."""
    saved = await _saved(upstream, "PATCH", f"/scheduled-tasks/{task_id}", details=changes)
    return _shown(saved, switched_on=await _switched_on(upstream))


async def delete_scheduled_task(upstream: Upstream, task_id: str) -> None:
    try:
        _ = await upstream.request("DELETE", f"/scheduled-tasks/{task_id}", _DELETED)
    except UpstreamError as error:
        if error.status_code == HTTPStatus.NOT_FOUND:
            raise _missing(task_id) from error
        raise


async def _saved(
    upstream: Upstream, method: str, path: str, *, details: Mapping[str, object]
) -> ScheduledTaskInfo:
    try:
        return await upstream.request(method, path, _TASK, json=dict(details))
    except UpstreamError as error:
        if error.status_code == HTTPStatus.BAD_REQUEST:
            raise ScheduleError(
                "Unique refused the schedule. Check that `cron` has five valid fields and that "
                "`timezone` is a name such as Europe/Zurich, not an offset. Nothing was saved."
            ) from error
        if error.status_code == HTTPStatus.NOT_FOUND:
            raise ScheduleError(
                "The task, the space or the chat does not exist, or is not the user's. "
                "Nothing was saved."
            ) from error
        raise


async def _switched_on(upstream: Upstream) -> bool | None:
    """None when it is unknown, which must not keep the user from their tasks."""
    try:
        return await upstream.flag_is_on(_FLAG)
    except UpstreamError:
        return None


def _missing(task_id: str) -> ScheduleError:
    return ScheduleError(f"The user has no scheduled task {task_id}.")


def _shown(task: ScheduledTaskInfo, *, switched_on: bool | None) -> ScheduledTask:
    if switched_on is False:
        problem = _SWITCHED_OFF
    elif task.assistant_id is None:
        problem = "Its space was deleted. Choose another one."
    elif task.blocked_reason is not None:
        problem = f"Unique blocked its last run: {task.blocked_reason}."
    else:
        problem = _UNKNOWN if switched_on is None else None
    return ScheduledTask(
        id=task.id,
        name=task.name,
        cron=task.cron_expression,
        timezone=task.timezone or "UTC",
        space_id=task.assistant_id,
        space_name=task.assistant_name,
        prompt=task.prompt,
        chat_id=task.chat_id,
        enabled=task.enabled,
        last_run_at=task.last_run_at,
        problem=problem,
    )


class ScheduledTask(BaseModel):
    """A prompt a space gets on a schedule."""

    id: str = Field(description="The task's id.")
    name: str | None = Field(description="Its label. Null when it has none.")
    cron: str = Field(description="When it runs: minute, hour, day of month, month, day of week.")
    timezone: str = Field(description="The time zone `cron` is in.")
    space_id: str | None = Field(description="The space that gets the prompt.")
    space_name: str | None = Field(description="That space's name.")
    prompt: str = Field(description="What the space is told on each run.")
    chat_id: str | None = Field(
        description="The chat every run goes on in. Null when each run opens a new one."
    )
    enabled: bool = Field(description="False while it is paused.")
    last_run_at: datetime | None = Field(description="When it last ran.")
    problem: str | None = Field(description="What keeps it from running, or may. Tell the user.")
