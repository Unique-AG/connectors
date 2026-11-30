"""Calls to the SEC made at once, which the pacer spaces, as several features do."""

import asyncio
from collections.abc import Coroutine, Iterable


async def gather[T](calls: Iterable[Coroutine[object, object, T]]) -> list[T]:
    """Each call's result, in order. The first failure, such as the SEC being busy, is raised as
    it is: a task group's ExceptionGroup is no ToolError, so the server would hide its message.
    """
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(call) for call in calls]
    except ExceptionGroup as failed:
        raise failed.exceptions[0] from failed
    return [task.result() for task in tasks]
