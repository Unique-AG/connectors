import asyncio

from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]

from referrals_mcp.contexts import JobStatus
from tests.offline_server import fake_network_settings
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.test_research_person import error_text
from tests.test_research_person import PERSON
from tests.test_research_person import TOOL


async def test_a_task_client_gets_the_finished_report_from_one_call(
    task_client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    task = await call_tool_task(task_client, TOOL, PERSON)
    await asyncio.sleep(0.5)
    still_working = (await task.status()).status
    space.hold = False

    report = JobStatus.model_validate((await task.result()).structured_content)

    assert still_working == "working"
    assert report.status == "done"
    assert report.report is not None
    assert report.report.text.startswith("## Executive summary")


async def test_the_transparent_client_call_returns_the_finished_report(
    task_client: McpClient,
) -> None:
    report = JobStatus.model_validate(
        (await task_client.call_tool(TOOL, PERSON)).structured_content
    )

    assert report.status == "done"


async def test_a_polling_client_is_not_given_a_task(client: McpClient, space: FakeSpace) -> None:
    space.hold = True

    report = JobStatus.model_validate((await client.call_tool(TOOL, PERSON)).structured_content)

    assert report.status == "running"


async def test_cancelling_the_task_deletes_the_report_chat(
    task_client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    task = await call_tool_task(task_client, TOOL, PERSON)
    await asyncio.sleep(0.2)

    await task.cancel()
    await asyncio.sleep(0.2)

    assert space.deleted == ["chat_1"]


async def test_a_failed_report_fails_the_task_with_the_reason(
    task_client: McpClient, space: FakeSpace
) -> None:
    space.answer = {"text": ""}
    task = await call_tool_task(task_client, TOOL, PERSON, raise_on_error=False)

    result = await task.result()

    assert error_text(result).startswith("The space")


async def test_keeps_a_task_s_result_for_longer_than_the_longest_run(
    task_client: McpClient, space: FakeSpace
) -> None:
    """The tasks engine keeps a result for 15 minutes by default, less than a network run."""
    space.hold = True
    task = await call_tool_task(task_client, TOOL, PERSON)

    ttl_ms = (await task.status()).ttl_ms

    assert ttl_ms is not None
    assert ttl_ms >= (fake_network_settings().max_run_seconds + 3600) * 1000
    await task.cancel()


async def test_a_task_s_status_message_says_how_far_the_job_has_got(
    task_client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    task = await call_tool_task(task_client, TOOL, PERSON)

    async with asyncio.timeout(5):
        while (message := (await task.status()).status_message) is None:
            await asyncio.sleep(0.01)
    await task.cancel()

    assert message is not None
    assert message.startswith("Researching the person: no steps yet, ")


async def test_a_polling_client_gets_progress_notifications_while_the_tool_waits(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    notified: list[tuple[float, float | None, str | None]] = []

    async def on_progress(progress: float, total: float | None, message: str | None) -> None:
        notified.append((progress, total, message))

    _ = await client.call_tool(TOOL, PERSON, progress_handler=on_progress)

    assert notified
    assert [p for p, *_ in notified] == sorted({p for p, *_ in notified})
    assert all(total is None for _, total, _ in notified)
    assert all(m is not None and m.startswith("Researching the person: ") for *_, m in notified)
