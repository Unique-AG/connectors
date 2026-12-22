"""How many researches a server runs at once: its pool users each run a few, and nothing waits."""

from collections.abc import AsyncIterator

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]  # its signature takes dict[str, Any]
from fastmcp_tasks import TasksExtension
import pytest

from referrals_mcp.mcp.progress import ProgressView
from referrals_mcp.upstream import UpstreamSettings
from tests.calls import error_text
from tests.calls import get_job
from tests.calls import status
from tests.network_data import NAMED
from tests.offline_server import build_server
from tests.offline_server import fake_job_settings
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.offline_server import PollingClient


@pytest.fixture
async def limited(
    upstream_settings: UpstreamSettings, space: FakeSpace
) -> AsyncIterator[PollingClient]:
    """A server whose three pool users run one research each."""
    jobs = fake_job_settings().model_copy(update={"max_jobs_per_user": 1})
    server = build_server(upstream_settings, space.transport(), jobs=jobs)
    async with PollingClient(server) as connected:
        yield connected


async def test_follows_a_running_research_to_its_end_however_often_it_is_polled(
    limited: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    running = status(await limited.call_tool("research_network", NAMED))
    for _ in range(20):
        assert (await get_job(limited, running.job_id)).status == "running"
        _ = await limited.call_tool(
            "show_progress",
            {"tool": "research_network", "arguments": NAMED, "job_id": running.job_id},
        )
    space.hold = False

    done = await get_job(limited, running.job_id)

    assert done.status == "done"


async def test_refuses_a_research_while_every_pool_user_runs_its_most(
    limited: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    for _ in range(3):
        _ = await limited.call_tool("research_network", NAMED)

    refused = await limited.call_tool("research_network", NAMED, raise_on_error=False)

    assert error_text(refused).startswith(
        "This server already runs, across the organisations it serves, as many researches as "
        "it may at once (3). A research takes 30 minutes to 2 hours, and the oldest of these "
        "started at "
    )
    assert len(space.bodies("/space/chat")) == 3


async def test_starts_as_many_researches_again_as_have_ended(
    limited: McpClient, space: FakeSpace
) -> None:
    for _ in range(5):
        assert status(await limited.call_tool("research_network", NAMED)).status == "done"

    assert len(space.bodies("/space/chat")) == 5


async def test_leaves_the_progress_of_an_earlier_research_as_it_was_when_refusing_one(
    limited: McpClient, space: FakeSpace
) -> None:
    earlier = status(await limited.call_tool("research_network", NAMED))
    space.hold = True
    for _ in range(3):
        _ = await limited.call_tool(
            "research_network", {"person": {"type": "id", "client_id": "cw-ab12cd"}}
        )
    _ = await limited.call_tool("research_network", NAMED, raise_on_error=False)

    shown = await limited.call_tool(
        "show_progress",
        {"tool": "research_network", "arguments": NAMED, "job_id": earlier.job_id},
    )

    assert ProgressView.model_validate(shown.structured_content).stage == "done"


async def test_shows_a_task_the_limits_refused_as_stopped(
    upstream_settings: UpstreamSettings, space: FakeSpace
) -> None:
    jobs = fake_job_settings().model_copy(update={"max_jobs_per_user": 1})
    server = build_server(upstream_settings, space.transport(), jobs=jobs)
    space.hold = True
    async with Client(server) as tasks:
        for _ in range(3):
            _ = await call_tool_task(tasks, "research_network", NAMED)
        refused = await call_tool_task(tasks, "research_network", NAMED, raise_on_error=False)
        _ = await refused.result()

        shown = await tasks.call_tool(
            "show_progress",
            {"tool": "research_network", "arguments": NAMED, "task_id": refused.task_id},
        )
        space.hold = False

    view = ProgressView.model_validate(shown.structured_content)
    assert (view.stage, view.message) == ("failed", "The research stopped.")
    assert len(space.bodies("/space/chat")) == 3


def test_runs_more_tasks_at_once_than_the_pool_runs_jobs_so_a_task_over_the_cap_is_refused(
    upstream_settings: UpstreamSettings, space: FakeSpace
) -> None:
    server: FastMCP = build_server(upstream_settings, space.transport())

    (tasks,) = [
        extension
        for extension in server._extensions.values()
        if isinstance(extension, TasksExtension)
    ]

    # Three pool users, two jobs each, and the spare slots a refused task ends in.
    assert tasks.docket_settings.concurrency == 6 + 4
