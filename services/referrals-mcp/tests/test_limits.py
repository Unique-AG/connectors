"""How many researches a server starts: per sign-in and hour, and at once."""

from collections.abc import AsyncIterator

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
    """A server that lets a sign-in start two researches an hour, and runs one at a time."""
    jobs = fake_job_settings().model_copy(update={"starts_per_hour": 2, "max_running": 1})
    server = build_server(upstream_settings, space.transport(), jobs=jobs)
    async with PollingClient(server) as connected:
        yield connected


async def test_refuses_a_research_past_the_hourly_limit(
    limited: McpClient, space: FakeSpace
) -> None:
    for _ in range(2):
        assert status(await limited.call_tool("research_network", NAMED)).status == "done"

    refused = await limited.call_tool("research_network", NAMED, raise_on_error=False)

    assert error_text(refused) == (
        "This sign-in has started 2 researches in the last hour, as many as it may. Try again "
        "later. Polling a job with get_job and show_progress is not limited, so the researches "
        "already running can still be followed."
    )
    assert len(space.bodies("/space/chat")) == 2


async def test_counts_a_finished_research_get_job_makes_again(
    limited: McpClient, space: FakeSpace
) -> None:
    done = status(await limited.call_tool("research_network", NAMED))
    again = await get_job(limited, done.job_id)

    refused = await limited.call_tool("get_job", {"job_id": done.job_id}, raise_on_error=False)

    assert again.restarted is True
    assert "started 2 researches in the last hour" in error_text(refused)
    assert len(space.bodies("/space/chat")) == 2


async def test_follows_a_running_research_to_its_end_however_often_it_is_polled(
    limited: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    running = status(await limited.call_tool("research_network", NAMED))
    for _ in range(20):
        assert (await get_job(limited, running.job_id)).status == "running"
        _ = await limited.call_tool(
            "show_progress", {"tool": "research_network", "arguments": NAMED}
        )
    space.hold = False

    done = await get_job(limited, running.job_id)

    assert done.status == "done"


async def test_refuses_a_research_while_the_most_it_runs_are_running(
    limited: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    _ = await limited.call_tool("research_network", NAMED)

    refused = await limited.call_tool("research_network", NAMED, raise_on_error=False)

    assert error_text(refused) == (
        "This server already runs as many researches as it may at once (1). Try again once one "
        "of them has finished."
    )
    assert len(space.bodies("/space/chat")) == 1


async def test_leaves_the_progress_of_an_earlier_research_as_it_was_when_refusing_one(
    limited: McpClient,
) -> None:
    for _ in range(2):
        _ = await limited.call_tool("research_network", NAMED)
    _ = await limited.call_tool("research_network", NAMED, raise_on_error=False)

    shown = await limited.call_tool(
        "show_progress", {"tool": "research_network", "arguments": NAMED}
    )

    assert ProgressView.model_validate(shown.structured_content).stage == "done"
