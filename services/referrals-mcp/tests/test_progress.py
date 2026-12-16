import asyncio

from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]
from mcp_types import TextContent
from mcp_types import TextResourceContents
from pydantic import JsonValue
import pytest

from referrals_mcp import contexts
from referrals_mcp.mcp.progress import ProgressBoard
from referrals_mcp.mcp.progress import ProgressView
from referrals_mcp.mcp.progress import ResearchTool
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.test_show_network import a_finished_network

APP_URI = "ui://referrals/progress.html"
RUNNING = ProgressView(stage="running", message="Researching the network: 3 steps, 1 min so far.")
ADA = contexts.Subject(first_name="Ada", last_name="Example", location="Exampleville")
PERSON: dict[str, JsonValue] = {
    "first_name": "Ada",
    "last_name": "Example",
    "location": "Exampleville",
}
NAMED: dict[str, JsonValue] = {"person": {"type": "name", **PERSON}}


@pytest.mark.parametrize(
    ("request_", "tool", "arguments"),
    [
        (contexts.ResearchPerson(subject=ADA), "research_person", PERSON),
        (contexts.ResearchNetwork(client=ADA), "research_network", NAMED),
        (contexts.GetNetwork(client=ADA), "get_network", NAMED),
        (
            contexts.ResearchNetwork(client="cw-ab12cd", leads=5),
            "research_network",
            {"person": {"type": "id", "client_id": "cw-ab12cd"}, "leads": 5},
        ),
        (
            contexts.ResearchLead(client="cw-ab12cd", lead="Ben Example", focus="his company"),
            "research_lead",
            {"client_id": "cw-ab12cd", "lead": "Ben Example", "focus": "his company"},
        ),
    ],
    ids=["research_person", "research_network", "get_network", "by id", "research_lead"],
)
def test_finds_a_job_by_the_arguments_of_the_call_that_started_it(
    request_: contexts.JobRequest, tool: ResearchTool, arguments: dict[str, JsonValue]
) -> None:
    board = ProgressBoard()
    board.record(request_, RUNNING)

    assert progress_of(board.read(tool, arguments)) == RUNNING


def test_finds_a_job_whatever_the_case_and_spacing_of_its_names() -> None:
    board = ProgressBoard()
    board.record(contexts.ResearchPerson(subject=ADA), RUNNING)

    found = progress_of(
        board.read(
            "research_person",
            {"first_name": " ada ", "last_name": "EXAMPLE", "location": "Exampleville"},
        )
    )

    assert found == RUNNING


@pytest.mark.parametrize(
    "arguments",
    [
        {"first_name": "Ben", "last_name": "Example", "location": "Exampleville"},
        {
            "person": {
                "type": "name",
                "first_name": "Ada",
                "last_name": "Example",
                "location": "Zug",
            }
        },
        {"unexpected": True},
    ],
    ids=["another person", "another place", "not a research call"],
)
def test_knows_no_job_for_other_arguments(arguments: dict[str, JsonValue]) -> None:
    board = ProgressBoard()
    board.record(contexts.ResearchPerson(subject=ADA), RUNNING)

    assert progress_of(board.read("research_person", arguments)) == ProgressView(
        stage="unknown", message=""
    )


def test_knows_no_job_for_the_same_arguments_of_another_tool() -> None:
    board = ProgressBoard()
    board.record(contexts.ResearchPerson(subject=ADA), RUNNING)

    assert progress_of(board.read("research_network", PERSON)).stage == "unknown"


def test_keeps_no_reason_for_a_failure_since_it_may_name_a_person() -> None:
    board = ProgressBoard()

    board.record(
        contexts.ResearchPerson(subject=ADA),
        ProgressView(
            stage="failed", message="The research failed: no Ada Example in Exampleville."
        ),
    )

    assert progress_of(board.read("research_person", PERSON)) == ProgressView(
        stage="failed", message="The research stopped."
    )


def test_forgets_a_job_after_a_day() -> None:
    now = [1000.0]
    board = ProgressBoard(clock=lambda: now[0])
    board.record(contexts.ResearchPerson(subject=ADA), RUNNING)

    now[0] += 86_400
    kept = progress_of(board.read("research_person", PERSON))
    now[0] += 1

    assert kept == RUNNING
    assert progress_of(board.read("research_person", PERSON)).stage == "unknown"


def test_forgets_the_oldest_job_beyond_a_thousand() -> None:
    board = ProgressBoard()
    board.record(contexts.ResearchPerson(subject=ADA), RUNNING)

    for number in range(1000):
        board.record(contexts.ResearchLead(client="cw-ab12cd", lead=f"Lead {number}"), RUNNING)

    assert progress_of(board.read("research_person", PERSON)).stage == "unknown"
    assert (
        progress_of(board.read("research_lead", {"client_id": "cw-ab12cd", "lead": "Lead 999"}))
        == RUNNING
    )


def test_counts_a_job_s_run_from_its_start_until_it_starts_again() -> None:
    now = [1000.0]
    board = ProgressBoard(clock=lambda: now[0])
    request_ = contexts.ResearchPerson(subject=ADA)
    board.start(request_)
    now[0] += 60
    board.record(request_, ProgressView(stage="done", message="Done in 1 min."))
    now[0] += 5
    done = board.read("research_person", PERSON)

    board.start(request_)

    assert done.running_seconds == 65.0
    assert board.read("research_person", PERSON).running_seconds == 0.0


def test_counts_a_job_s_run_from_its_first_record_without_a_start() -> None:
    now = [1000.0]
    board = ProgressBoard(clock=lambda: now[0])
    board.record(contexts.ResearchPerson(subject=ADA), RUNNING)
    now[0] += 30

    assert board.read("research_person", PERSON).running_seconds == 30.0


def test_keeps_a_network_job_under_one_key_when_it_moves_to_get_network() -> None:
    board = ProgressBoard()
    board.record(contexts.ResearchNetwork(client=ADA), RUNNING)
    done = ProgressView(stage="done", message="Done in 2 min.")

    board.record(contexts.GetNetwork(client=ADA), done)

    assert progress_of(board.read("get_network", NAMED)) == done


async def test_the_progress_view_reads_a_running_task_s_progress(
    task_client: McpClient, space: FakeSpace
) -> None:
    a_finished_network(space)
    space.hold = True
    task = await call_tool_task(task_client, "research_network", NAMED)

    async with asyncio.timeout(5):
        while not (
            view := await read_progress(task_client, "research_network", NAMED)
        ).message.startswith("Researching the network"):
            await asyncio.sleep(0.01)
    space.hold = False
    _ = await task.result()
    done = await read_progress(task_client, "research_network", NAMED)

    assert view.stage == "running"
    assert view.message.startswith("Researching the network: no steps yet, ")
    assert done.stage == "done"
    assert done.message.startswith("Done in ")


async def test_the_progress_view_reads_the_progress_a_polling_client_s_get_job_moves_on(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    _ = await client.call_tool("research_person", PERSON)

    view = await read_progress(client, "research_person", PERSON)

    assert view.stage == "running"
    assert view.message.startswith("Researching the person: ")


async def test_the_progress_view_reads_how_long_the_job_has_run(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    _ = await client.call_tool("research_person", PERSON)

    result = await client.call_tool(
        "show_progress", {"tool": "research_person", "arguments": PERSON}
    )
    running_seconds = ProgressView.model_validate(result.structured_content).running_seconds

    assert running_seconds is not None
    assert 0 <= running_seconds < 5


async def test_the_progress_view_reads_why_a_job_failed(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = {"text": "", "completedAt": "2026-12-11T10:00:00.000Z"}
    _ = await client.call_tool("research_person", PERSON, raise_on_error=False)

    view = await read_progress(client, "research_person", PERSON)

    assert view == ProgressView(stage="failed", message="The research stopped.")


async def test_the_progress_view_reads_a_job_that_failed_before_it_had_a_chat(
    client: McpClient, space: FakeSpace
) -> None:
    space.message_errors = [400]
    _ = await client.call_tool("research_person", PERSON, raise_on_error=False)

    view = await read_progress(client, "research_person", PERSON)

    assert view == ProgressView(stage="failed", message="The research stopped.")


async def test_links_the_research_tools_to_the_progress_app_and_serves_it(
    client: McpClient,
) -> None:
    tools = {tool.name: tool for tool in await client.list_tools()}

    linked = {
        name
        for name, tool in tools.items()
        if tool.meta is not None and tool.meta.get("ui") == {"resourceUri": APP_URI}
    }
    (app,) = await client.read_resource(APP_URI)

    assert linked == {
        "research_person",
        "research_network",
        "get_network",
        "research_lead",
        "show_progress",
    }
    assert isinstance(app, TextResourceContents)
    assert app.mime_type == "text/html;profile=mcp-app"


async def test_tells_the_model_the_progress_is_shown_and_not_to_call_again(
    client: McpClient,
) -> None:
    result = await client.call_tool(
        "show_progress", {"tool": "research_person", "arguments": PERSON}
    )

    (content,) = result.content
    assert isinstance(content, TextContent)
    assert content.text.startswith("The progress is shown to the user and updates by itself.")
    assert ProgressView.model_validate(result.structured_content).stage == "unknown"


async def read_progress(
    client: McpClient, tool: ResearchTool, arguments: dict[str, JsonValue]
) -> ProgressView:
    result = await client.call_tool("show_progress", {"tool": tool, "arguments": arguments})
    return progress_of(ProgressView.model_validate(result.structured_content))


def progress_of(view: ProgressView) -> ProgressView:
    """The view without how long its job has run, which each test's clock sets."""
    return view.model_copy(update={"running_seconds": None})
