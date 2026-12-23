"""One sign-in never learns of another's research, as two callers of one server would try."""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]  # its signature takes dict[str, Any]
import httpx2
from mcp_configs import ServerSettings
import pytest
from starlette.testclient import TestClient

from referrals_mcp.mcp import http_app
from referrals_mcp.mcp.progress import ProgressView
from referrals_mcp.upstream import UpstreamSettings
from tests.calls import error_text
from tests.calls import status
from tests.network_data import NAMED
from tests.offline_server import BASE_URL
from tests.offline_server import build_server
from tests.offline_server import FakeSpace
from tests.test_auth import client_auth_settings
from tests.test_auth import sign_in
from tests.test_auth import sign_in_other
from tests.test_auth import token

LOST_SIGN_IN = (
    "This call has lost the sign-in that made it, so it did not run. Call the tool again."
)

# The same person, written as another caller might guess it.
GUESSED = {
    "person": {
        "type": "name",
        "first_name": " ada ",
        "last_name": "EXAMPLE",
        "location": "exampleville",
    }
}


@pytest.fixture
def app(upstream_settings: UpstreamSettings, space: FakeSpace) -> FastMCP:
    return build_server(upstream_settings, space.transport(), auth=client_auth_settings())


@pytest.fixture
async def served(app: FastMCP, server_settings: ServerSettings) -> AsyncIterator[TestClient]:
    """The HTTP app, running, with a client for `/authorize` and `/token`."""
    served = http_app(app, server_settings)
    with TestClient(served, base_url=BASE_URL, follow_redirects=False) as http:
        yield http


class _PollingHttpClient(Client[StreamableHttpTransport]):
    """A client that does not advertise the tasks extension, so a research returns a job id."""

    _auto_internal_extensions: bool = False


@asynccontextmanager
async def calling_as(
    http: TestClient, access_token: str, *, polling: bool = False
) -> AsyncGenerator[Client[StreamableHttpTransport]]:
    """An MCP client that calls the running app over HTTP with `access_token`, `polling` for a
    job id rather than waiting on a task.
    """

    def in_process(
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
        *,
        follow_redirects: bool = True,  # FastMCP passes it beyond the SDK's factory protocol
    ) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            follow_redirects=follow_redirects,
            transport=httpx2.ASGITransport(app=http.app),
            headers=headers,
            timeout=timeout,
            auth=auth,
        )

    transport = StreamableHttpTransport(
        f"{BASE_URL}/mcp", auth=access_token, httpx_client_factory=in_process
    )
    async with (_PollingHttpClient if polling else Client)(transport) as client:
        yield client


async def progress(client: Client[StreamableHttpTransport], **ids: str) -> ProgressView:
    result = await client.call_tool(
        "show_progress", {"tool": "research_network", "arguments": GUESSED, **ids}
    )
    return ProgressView.model_validate(result.structured_content)


async def test_another_sign_in_learns_nothing_of_a_research_by_its_task_id(
    served: TestClient,
) -> None:
    first, other = sign_in(served), sign_in(served)
    async with calling_as(served, str(first["access_token"])) as client:
        task = await call_tool_task(client, "research_network", NAMED)
        _ = await task.result()
        own = await progress(client, task_id=task.task_id)

    async with calling_as(served, str(other["access_token"])) as guesser:
        guessed = await guesser.call_tool(
            "show_progress",
            {"tool": "research_network", "arguments": GUESSED, "task_id": task.task_id},
            raise_on_error=False,
        )

    assert own.stage == "done"
    # The same refusal as for an id that names no task at all.
    assert error_text(guessed) == (
        f"No research task of yours has the id `{task.task_id}`. Pass the `taskId` of the "
        "background task research_network started, copied exactly as that call gave it, or the "
        "job_id it came back with."
    )


async def test_another_sign_in_of_the_client_learns_nothing_of_a_research_by_its_job_id(
    served: TestClient,
) -> None:
    first, other = sign_in(served), sign_in(served)
    async with calling_as(served, str(first["access_token"]), polling=True) as client:
        done = status(await client.call_tool("research_network", NAMED))
        own = await progress(client, job_id=done.job_id)

    async with calling_as(served, str(other["access_token"]), polling=True) as guesser:
        guessed = await progress(guesser, job_id=done.job_id)

    assert own.stage == "done"
    assert guessed == ProgressView(stage="unknown", message="")


async def test_a_refreshed_sign_in_still_reads_its_own_research(served: TestClient) -> None:
    first = sign_in(served)
    async with calling_as(served, str(first["access_token"])) as client:
        task = await call_tool_task(client, "research_network", NAMED)
        _ = await task.result()
    refreshed = token(
        served, {"grant_type": "refresh_token", "refresh_token": str(first["refresh_token"])}
    )

    async with calling_as(served, str(refreshed["access_token"])) as client:
        own = await progress(client, task_id=task.task_id)

    assert own.stage == "done"
    assert own.network_id is not None


async def test_a_call_that_lost_its_sign_in_runs_nothing_on_a_server_that_requires_one(
    app: FastMCP, space: FakeSpace
) -> None:
    # In process, a call carries no token, as a background task whose stored context
    # fastmcp-tasks lost runs.
    async with Client(app) as tokenless:
        started = await tokenless.call_tool("research_network", NAMED, raise_on_error=False)
        shown = await tokenless.call_tool(
            "show_progress",
            {"tool": "research_network", "arguments": NAMED},
            raise_on_error=False,
        )

    assert error_text(started) == LOST_SIGN_IN
    assert error_text(shown) == LOST_SIGN_IN
    assert space.bodies("/space/chat") == []


async def test_another_client_gets_nothing_of_a_research_by_its_ids(served: TestClient) -> None:
    own, other = sign_in(served), sign_in_other(served)
    async with calling_as(served, str(own["access_token"])) as client:
        done = status(await client.call_tool("research_network", NAMED))
    assert done.network is not None
    network_id = done.network.network_id
    assert network_id is not None

    async with calling_as(served, str(other["access_token"])) as guesser:
        job = await guesser.call_tool("get_job", {"job_id": done.job_id}, raise_on_error=False)
        people = await guesser.call_tool(
            "get_network_people", {"network_id": network_id}, raise_on_error=False
        )
        records = await guesser.call_tool(
            "get_research_records", {"network_id": network_id}, raise_on_error=False
        )

    assert error_text(job).startswith("This is not a job id this server gave")
    assert error_text(people).startswith("This is not a network_id this server gave")
    assert error_text(records).startswith("This is not a network_id this server gave")


async def test_holds_each_client_to_its_own_cap(served: TestClient, space: FakeSpace) -> None:
    own, other = sign_in(served), sign_in_other(served)
    space.hold = True
    async with calling_as(served, str(other["access_token"]), polling=True) as capped:
        for _ in range(3):
            assert status(await capped.call_tool("research_network", NAMED)).status == "running"
        refused = await capped.call_tool("research_network", NAMED, raise_on_error=False)
    async with calling_as(served, str(own["access_token"]), polling=True) as client:
        started = status(await client.call_tool("research_network", NAMED))

    assert error_text(refused).startswith(
        "Your organisation already runs as many researches as it may at once (3)."
    )
    assert started.status == "running"
