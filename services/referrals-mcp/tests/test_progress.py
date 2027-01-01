import asyncio
from collections.abc import AsyncIterator
import time

from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]
from mcp_types import TextContent
from pydantic import JsonValue
import pytest

from referrals_mcp import contexts
from referrals_mcp.mcp.progress import ProgressBoard
from referrals_mcp.mcp.progress import ProgressView
from referrals_mcp.mcp.progress import ResearchTool
from referrals_mcp.mcp.progress import takes_arguments
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import UpstreamSettings
from tests.calls import get_job
from tests.calls import network
from tests.calls import status
from tests.network_data import answer
from tests.network_data import fake_handles
from tests.network_data import LEAD_BLOCK
from tests.network_data import NAMED
from tests.network_data import network_id
from tests.network_data import sealed_file
from tests.offline_server import fake_job_settings
from tests.offline_server import fake_network_settings
from tests.offline_server import fake_persistence
from tests.offline_server import FakeSpace
from tests.offline_server import HANDLE_KEY
from tests.offline_server import McpClient

RUNNING = ProgressView(
    stage="running", message="Researching the network: 3 steps, 1 min so far.", steps=3
)
# The grant of the sign-in the board's tests call as.
CALLER = "g-caller"
LOCAL = fake_handles(HANDLE_KEY).client_key("")
NETWORK = contexts.NetworkSource(
    content_id="cont_1",
    client_id="cw-ab12cd",
    user_id="user_fake",
    client_key=LOCAL,
    issued_at=time.time(),
)
# The one local caller of a server without sign-in.
CLIENT = contexts.ClientScope(key=LOCAL, max_running_jobs=None)


@pytest.fixture
async def jobs(
    upstream_settings: UpstreamSettings, space: FakeSpace
) -> AsyncIterator[contexts.Jobs]:
    async with open_upstream(upstream_settings, space.transport()) as upstream:
        yield contexts.Jobs(
            upstreams=upstream,
            client_caps={},
            store=fake_persistence().job_store,
            settings=fake_job_settings(),
            handles=fake_handles(HANDLE_KEY),
            network=fake_network_settings(),
        )


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("research_network", NAMED),
        ("research_network", {"person": {"type": "id", "client_id": "cw-ab12cd"}, "leads": 5}),
        ("research_news", {**NAMED, "since": "2026-10-01", "minutes": 10}),
        (
            "research_lead",
            {"network_id": network_id(HANDLE_KEY), "lead": "cn-0123456789ab"},
        ),
        (
            "research_lead",
            {
                "network_id": network_id(HANDLE_KEY, issued_at=time.time() - 86_401),
                "lead": "Ben Example",
            },
        ),
    ],
    ids=[
        "research_network",
        "by id",
        "research_news",
        "research_lead",
        "a network id more than a day old",
    ],
)
def test_takes_the_arguments_of_the_call_that_started_the_job(
    jobs: contexts.Jobs, tool: ResearchTool, arguments: dict[str, JsonValue]
) -> None:
    assert takes_arguments(tool, arguments, jobs, client=CLIENT)


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("research_network", {"unexpected": True}),
        ("research_news", {"since": "2026-10-01"}),
        ("research_lead", NAMED),
        (
            "research_lead",
            {"network_id": network_id(b"A" * 43 + b"="), "lead": "cn-0123456789ab"},
        ),
    ],
    ids=[
        "not a research call",
        "news of nobody",
        "a network's arguments",
        "a network id another server gave",
    ],
)
def test_refuses_arguments_the_research_tool_would_refuse(
    jobs: contexts.Jobs, tool: ResearchTool, arguments: dict[str, JsonValue]
) -> None:
    assert not takes_arguments(tool, arguments, jobs, client=CLIENT)


def test_keeps_two_jobs_apart_by_their_ids() -> None:
    board = ProgressBoard()
    board.start(CALLER, ("progress-1", "task-1"))
    board.start(CALLER, ("progress-2",))

    board.record(CALLER, ("progress-2",), ProgressView(stage="failed", message="Out of users."))

    first = ProgressView(stage="running", message="Starting the research.")
    assert progress_of(board.read(CALLER, "progress-1")) == first
    assert progress_of(board.read(CALLER, "task-1")) == first
    assert progress_of(board.read(CALLER, "progress-2")).stage == "failed"


def test_knows_no_job_of_another_sign_in_by_its_id() -> None:
    board = ProgressBoard()
    board.record(CALLER, ("progress-1",), RUNNING)

    assert board.read("g-other", "progress-1").stage == "unknown"


def test_keeps_no_reason_for_a_failure_since_it_may_name_a_person() -> None:
    board = ProgressBoard()

    board.record(
        CALLER,
        ("progress-1",),
        ProgressView(
            stage="failed", message="The research failed: no Ada Example in Exampleville.", steps=4
        ),
    )

    assert progress_of(board.read(CALLER, "progress-1")) == ProgressView(
        stage="failed", message="The research stopped.", steps=4
    )


def test_forgets_a_job_after_the_longest_a_job_id_lives_with_a_night_the_clocks_go_back() -> None:
    now = [1000.0]
    board = ProgressBoard(clock=lambda: now[0])
    board.record(CALLER, ("progress-1",), RUNNING)

    now[0] += 9 * 86_400
    kept = progress_of(board.read(CALLER, "progress-1"))
    now[0] += 1

    assert kept == RUNNING
    assert board.read(CALLER, "progress-1").stage == "unknown"


def test_forgets_the_oldest_entry_beyond_two_thousand() -> None:
    board = ProgressBoard()
    board.record(CALLER, ("first",), RUNNING)

    for number in range(2000):
        board.record(CALLER, (f"job-{number}",), RUNNING)

    assert board.read(CALLER, "first").stage == "unknown"
    assert progress_of(board.read(CALLER, "job-1999")) == RUNNING


def test_counts_a_job_s_run_from_its_start() -> None:
    now = [1000.0]
    board = ProgressBoard(clock=lambda: now[0])
    board.start(CALLER, ("progress-1",))
    now[0] += 60
    board.record(CALLER, ("progress-1",), ProgressView(stage="done", message="Done in 1 min."))
    now[0] += 5

    assert board.read(CALLER, "progress-1").running_seconds == 65.0


def test_counts_a_job_s_run_from_its_first_record_without_a_start() -> None:
    now = [1000.0]
    board = ProgressBoard(clock=lambda: now[0])
    board.record(CALLER, ("progress-1",), RUNNING)
    now[0] += 30

    assert board.read(CALLER, "progress-1").running_seconds == 30.0


async def test_the_progress_view_follows_a_task_by_its_id_to_its_network(
    task_client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    task = await call_tool_task(task_client, "research_network", NAMED)

    async with asyncio.timeout(5):
        while not (
            view := await read_progress(
                task_client, "research_network", NAMED, task_id=task.task_id
            )
        ).message.startswith("Researching the network"):
            await asyncio.sleep(0.01)
    space.hold = False
    result = status(await task.result())
    done = await read_progress(task_client, "research_network", NAMED, task_id=task.task_id)

    assert view.stage == "running"
    assert view.message.startswith("Researching the network: no steps yet, ")
    assert view.network_id is None
    assert done.stage == "done"
    assert done.message.startswith("Done in ")
    assert done.network_id is not None
    assert sealed_file(HANDLE_KEY, done.network_id) == ("cont_1", "cw-ab12cd")
    assert network(result).network_id is not None


async def test_the_progress_view_follows_a_polling_client_s_job_by_its_job_id(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    running = status(await client.call_tool("research_network", NAMED))

    view = await read_progress(client, "research_network", NAMED, job_id=running.job_id)

    assert view.stage == "running"
    assert view.message.startswith("Researching the network: ")
    assert view.steps == 0


async def test_the_progress_view_tells_two_jobs_for_one_person_apart(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    first = status(await client.call_tool("research_network", NAMED))
    second = status(await client.call_tool("research_network", NAMED))
    space.hold = False
    done = await get_job(client, first.job_id)

    first_view = await read_progress(client, "research_network", NAMED, job_id=first.job_id)
    second_view = await read_progress(client, "research_network", NAMED, job_id=second.job_id)
    # Any job_id the job was given opens to the same job.
    again = await read_progress(client, "research_network", NAMED, job_id=done.job_id)

    assert done.status == "done"
    assert first_view.stage == "done"
    assert again == first_view
    assert second_view.stage == "running"


async def test_the_progress_view_reads_a_lead_s_research_and_its_network(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer(LEAD_BLOCK)
    arguments: dict[str, JsonValue] = {
        "network_id": network_id(HANDLE_KEY),
        "lead": "cn-0123456789ab",
    }
    done = status(await client.call_tool("research_lead", arguments))

    view = await read_progress(client, "research_lead", arguments, job_id=done.job_id)

    assert view.stage == "done"
    assert view.network_id is not None
    assert sealed_file(HANDLE_KEY, view.network_id) == ("cont_1", "cw-ab12cd")


async def test_the_progress_view_reads_how_long_the_job_has_run(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    running = status(await client.call_tool("research_network", NAMED))

    result = await client.call_tool(
        "show_progress",
        {"tool": "research_network", "arguments": NAMED, "job_id": running.job_id},
    )
    running_seconds = ProgressView.model_validate(result.structured_content).running_seconds

    assert running_seconds is not None
    assert 0 <= running_seconds < 5


async def test_the_progress_view_reads_that_a_job_failed(
    task_client: McpClient, space: FakeSpace
) -> None:
    space.answer = {"text": "", "completedAt": "2026-12-11T10:00:00.000Z"}
    task = await call_tool_task(task_client, "research_network", NAMED, raise_on_error=False)
    _ = await task.result()

    view = await read_progress(task_client, "research_network", NAMED, task_id=task.task_id)

    assert view == ProgressView(stage="failed", message="The research stopped.")


async def test_the_progress_view_reads_a_job_that_failed_before_it_had_a_chat(
    task_client: McpClient, space: FakeSpace
) -> None:
    space.message_errors = [400]
    task = await call_tool_task(task_client, "research_network", NAMED, raise_on_error=False)
    _ = await task.result()

    view = await read_progress(task_client, "research_network", NAMED, task_id=task.task_id)

    assert view == ProgressView(stage="failed", message="The research stopped.")


async def test_tells_the_model_the_progress_is_shown_and_not_to_call_again(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    running = status(await client.call_tool("research_network", NAMED))

    result = await client.call_tool(
        "show_progress",
        {"tool": "research_network", "arguments": NAMED, "job_id": running.job_id},
    )

    (content,) = result.content
    assert isinstance(content, TextContent)
    assert content.text.startswith("The progress is shown to the user and updates by itself.")


@pytest.mark.parametrize(
    ("ids", "error"),
    [
        ({}, "Say which research to show: pass the job_id research_network came back with"),
        ({"job_id": "not-a-job"}, "This is not a job id this server gave"),
        ({"task_id": "k11hqg0b2"}, "No research task of yours has the id `k11hqg0b2`."),
    ],
    ids=["no id", "a job id this server did not give", "a task id of no task"],
)
async def test_tells_the_model_which_research_to_name(
    client: McpClient, ids: dict[str, str], error: str
) -> None:
    result = await client.call_tool(
        "show_progress",
        {"tool": "research_network", "arguments": NAMED, **ids},
        raise_on_error=False,
    )

    assert result.is_error
    (content,) = result.content
    assert isinstance(content, TextContent)
    assert content.text.startswith(error)


async def test_tells_the_model_when_it_cannot_read_the_arguments(client: McpClient) -> None:
    result = await client.call_tool(
        "show_progress",
        {"tool": "research_network", "arguments": {"person": "Ada Example"}, "task_id": "t-1"},
        raise_on_error=False,
    )

    assert result.is_error
    (content,) = result.content
    assert isinstance(content, TextContent)
    assert content.text.startswith("These are not arguments research_network takes.")


@pytest.mark.parametrize(
    "block",
    [
        {"status": "not_found"},
        {"status": "needs_choice", "candidates": [{"id": "cn-0123456789ab", "name": "Bea"}]},
    ],
    ids=["not_found", "needs_choice"],
)
async def test_the_progress_view_gets_no_network_for_a_lead_the_space_could_not_pick(
    client: McpClient, space: FakeSpace, block: dict[str, object]
) -> None:
    space.answer = answer({"schema": "network-answer", "schema_version": 1, **block})
    arguments: dict[str, JsonValue] = {
        "network_id": network_id(HANDLE_KEY),
        "lead": "cn-0123456789ab",
    }
    done = status(await client.call_tool("research_lead", arguments))

    view = await read_progress(client, "research_lead", arguments, job_id=done.job_id)

    assert view.stage == "done"
    assert view.network_id is None


async def read_progress(
    client: McpClient, tool: ResearchTool, arguments: dict[str, JsonValue], **ids: str
) -> ProgressView:
    result = await client.call_tool("show_progress", {"tool": tool, "arguments": arguments, **ids})
    return progress_of(ProgressView.model_validate(result.structured_content))


def progress_of(view: ProgressView) -> ProgressView:
    """The view without how long its job has run, which each test's clock sets."""
    return view.model_copy(update={"running_seconds": None})
