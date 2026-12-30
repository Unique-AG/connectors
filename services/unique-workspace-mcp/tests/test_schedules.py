from collections.abc import Awaitable, Callable
from typing import cast

from fastmcp.exceptions import ToolError
import pytest

from tests.conftest import CallTool
from tests.conftest import Json
from tests.fake_unique import FakeUnique

type Create = Callable[..., Awaitable[Json]]


@pytest.fixture
def space(unique: FakeUnique) -> str:
    return unique.add_space("Research")


@pytest.fixture
def create(call_tool: CallTool, space: str) -> Create:
    async def call(**details: object) -> Json:
        given: Json = {
            "name": "Weekly news",
            "space_id": space,
            "prompt": "Summarise the news.",
            "cron": "0 9 * * 1",
            "timezone": "Europe/Zurich",
        }
        return await call_tool("create_scheduled_task", **(given | details))

    return call


async def listed(call_tool: CallTool) -> list[Json]:
    return cast(list[Json], (await call_tool("list_scheduled_tasks"))["result"])


async def test_creates_a_task_and_lists_it(
    call_tool: CallTool, unique: FakeUnique, create: Create
) -> None:
    created = await create()

    assert (created["cron"], created["timezone"]) == ("0 9 * * 1", "Europe/Zurich")
    assert (created["enabled"], created["problem"], created["chat_id"]) == (True, None, None)
    assert "chatId" not in unique.sent("POST", "/scheduled-tasks")[0]
    assert await listed(call_tool) == [created]


async def test_pauses_and_resumes_without_touching_the_rest(
    call_tool: CallTool, unique: FakeUnique, create: Create
) -> None:
    created = await create()

    paused = await call_tool("update_scheduled_task", task_id=created["id"], enabled=False)
    resumed = await call_tool("update_scheduled_task", task_id=created["id"], enabled=True)

    assert paused == created | {"enabled": False}
    assert resumed == created
    path = f"/scheduled-tasks/{created['id']}"
    assert unique.sent("PATCH", path) == [{"enabled": False}, {"enabled": True}]


async def test_goes_back_to_a_new_chat_for_each_run(call_tool: CallTool, create: Create) -> None:
    created = await create(chat_id="chat_1")

    changed = await call_tool(
        "update_scheduled_task", task_id=created["id"], new_chat_each_run=True
    )

    assert (created["chat_id"], changed["chat_id"]) == ("chat_1", None)


async def test_deletes_a_task(call_tool: CallTool, create: Create) -> None:
    created = await create()

    _ = await call_tool("delete_scheduled_task", task_id=created["id"])

    assert await listed(call_tool) == []
    with pytest.raises(ToolError, match="no scheduled task"):
        await call_tool("delete_scheduled_task", task_id=created["id"])


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({}, "Say what to change"),
        ({"cron": "0 9 * * *"}, "cron and timezone together"),
        ({"chat_id": "chat_1", "new_chat_each_run": True}, "either chat_id"),
        ({"space_id": "assistant_other"}, "has no space"),
        ({"enabled": False}, "does not exist"),
    ],
)
async def test_refuses_a_change_that_cannot_work(
    call_tool: CallTool, changes: Json, why: str
) -> None:
    with pytest.raises(ToolError, match=why):
        await call_tool("update_scheduled_task", task_id="task_none", **changes)


async def test_creates_nothing_in_a_space_the_user_cannot_open(
    unique: FakeUnique, create: Create
) -> None:
    with pytest.raises(ToolError, match="has no space"):
        _ = await create(space_id="assistant_other")

    assert unique.schedules == {}


async def test_creates_nothing_while_the_company_has_the_feature_off(
    unique: FakeUnique, create: Create
) -> None:
    unique.schedules_flag = False

    with pytest.raises(ToolError, match="switched off for the user's company"):
        _ = await create()

    assert unique.schedules == {}


async def test_says_when_it_cannot_tell_whether_the_feature_is_on(
    unique: FakeUnique, create: Create
) -> None:
    unique.failing["POST /flags-service"] = 500

    assert "cannot tell" in str((await create())["problem"])


@pytest.mark.parametrize(
    ("state", "problem"),
    [
        ({"blockedReason": "SPACE_ACCESS_DENIED"}, "SPACE_ACCESS_DENIED"),
        ({"assistantId": None}, "space was deleted"),
    ],
)
async def test_shows_what_keeps_a_task_from_running(
    *, call_tool: CallTool, unique: FakeUnique, create: Create, state: Json, problem: str
) -> None:
    created = await create()
    unique.schedules[str(created["id"])] |= state

    (task,) = await listed(call_tool)

    assert problem in str(task["problem"])


async def test_explains_a_schedule_unique_refuses(unique: FakeUnique, create: Create) -> None:
    unique.failing["POST /scheduled-tasks"] = 400

    with pytest.raises(ToolError, match="refused the schedule"):
        _ = await create(cron="99 9 * * 1")


@pytest.mark.parametrize(
    "details", [{"cron": "0 9 * *"}, {"timezone": "+02:00"}, {"timezone": "CET"}]
)
async def test_takes_only_five_fields_and_a_named_zone(create: Create, details: Json) -> None:
    with pytest.raises(ToolError, match="validation error"):
        _ = await create(**details)
