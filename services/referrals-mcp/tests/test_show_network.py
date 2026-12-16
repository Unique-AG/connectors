from collections.abc import Sequence
import json

from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]
from mcp_types import TextContent
from mcp_types import TextResourceContents

from referrals_mcp.contexts import JobStatus
from referrals_mcp.contexts import NetworkMap
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.test_networks import answer
from tests.test_networks import CLIENT
from tests.test_networks import DONE_BLOCK
from tests.test_networks import LEAD
from tests.test_networks import NAMED
from tests.test_networks import network
from tests.test_networks import RESULT_FILE
from tests.test_research_person import error_text
from tests.test_research_person import get_job
from tests.test_research_person import status

APP_URI = "ui://referrals/network.html"
SHOW_IT = (
    "Then call show_network with map_id to show the network as a map. Never draw the network "
    "yourself."
)


def a_finished_network(space: FakeSpace, **result: object) -> None:
    space.answer = answer(DONE_BLOCK)
    space.files = {"cont_1": json.dumps({**RESULT_FILE, **result})}


async def map_id_of_a_finished_network(client: McpClient, space: FakeSpace) -> str:
    a_finished_network(space)
    map_id = network(status(await client.call_tool("research_network", NAMED))).map_id
    assert map_id is not None
    return map_id


def text_of(content: Sequence[object]) -> str:
    (block,) = content
    assert isinstance(block, TextContent)
    return block.text


async def test_shows_the_network_a_finished_result_names(
    client: McpClient, space: FakeSpace
) -> None:
    map_id = await map_id_of_a_finished_network(client, space)

    result = await client.call_tool("show_network", {"map_id": map_id})

    shown = NetworkMap.model_validate(result.structured_content)
    assert shown.client is not None
    assert shown.client.client_id == CLIENT["client_id"]
    assert [lead.id for lead in shown.leads] == [LEAD["id"]]
    assert shown.generated_at == "2026-12-15T10:00:00+00:00"


async def test_says_the_map_is_shown_to_a_client_that_declares_apps(
    app_client: McpClient, space: FakeSpace
) -> None:
    map_id = await map_id_of_a_finished_network(app_client, space)

    result = await app_client.call_tool("show_network", {"map_id": map_id})

    assert text_of(result.content) == (
        "The map of the network is shown to the user. Do not draw it yourself."
    )


async def test_claims_no_map_on_screen_to_a_client_that_declares_no_apps(
    client: McpClient, space: FakeSpace
) -> None:
    map_id = await map_id_of_a_finished_network(client, space)

    result = await client.call_tool("show_network", {"map_id": map_id})

    assert text_of(result.content).startswith(
        "The map is shown to the user if this client displays MCP Apps. Do not draw the network "
        "yourself"
    )


async def test_tells_a_client_that_declares_no_apps_to_show_the_map(
    client: McpClient, space: FakeSpace
) -> None:
    a_finished_network(space)

    result = status(await client.call_tool("research_network", NAMED))

    assert network(result).map_id is not None
    assert result.next_step.endswith(SHOW_IT)


async def test_gives_the_map_to_a_client_that_polls_with_get_job(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    a_finished_network(space)
    running = status(await client.call_tool("research_network", NAMED))
    space.hold = False

    done = await get_job(client, running.job_id)

    assert network(done).map_id is not None
    assert done.next_step.endswith(SHOW_IT)


async def test_gives_the_map_to_a_client_that_runs_the_tool_as_a_task(
    task_client: McpClient, space: FakeSpace
) -> None:
    a_finished_network(space)

    task = await call_tool_task(task_client, "research_network", NAMED)
    result = JobStatus.model_validate((await task.result()).structured_content)

    assert network(result).map_id is not None
    assert result.next_step.endswith(SHOW_IT)


async def test_says_a_partial_network_is_partial_before_the_map(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer({**DONE_BLOCK, "status": "partial"})
    space.files = {"cont_1": json.dumps({**RESULT_FILE, "status": "partial"})}

    result = status(await client.call_tool("research_network", NAMED))

    assert result.next_step.endswith(
        f"Say that the research stopped before it covered everyone. {SHOW_IT}"
    )


async def test_gives_no_map_when_the_result_file_cannot_be_read(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer(DONE_BLOCK)

    result = status(await client.call_tool("research_network", NAMED))

    assert network(result).map_id is None
    assert "show_network" not in result.next_step


async def test_gives_no_map_for_a_network_of_nobody(client: McpClient, space: FakeSpace) -> None:
    a_finished_network(space, people=[])

    result = status(await client.call_tool("research_network", NAMED))

    assert network(result).map_id is None


async def test_gives_no_map_for_one_lead(client: McpClient, space: FakeSpace) -> None:
    space.answer = answer({"status": "done", "client": CLIENT, "lead": LEAD})

    result = status(
        await client.call_tool(
            "research_lead", {"client_id": CLIENT["client_id"], "lead": LEAD["id"]}
        )
    )

    assert network(result).map_id is None


async def test_refuses_a_job_id_as_a_map_id(client: McpClient, space: FakeSpace) -> None:
    space.hold = True
    job_id = status(await client.call_tool("research_network", NAMED)).job_id

    result = await client.call_tool("show_network", {"map_id": job_id}, raise_on_error=False)

    assert error_text(result).startswith("This is not a map_id this server gave")


async def test_refuses_a_map_id_as_a_job_id(client: McpClient, space: FakeSpace) -> None:
    map_id = await map_id_of_a_finished_network(client, space)

    result = await client.call_tool("get_job", {"job_id": map_id}, raise_on_error=False)

    assert error_text(result).startswith("This is not a job id this server gave")


async def test_fails_when_the_result_file_is_gone_by_then(
    client: McpClient, space: FakeSpace
) -> None:
    map_id = await map_id_of_a_finished_network(client, space)
    space.files = {}

    result = await client.call_tool("show_network", {"map_id": map_id}, raise_on_error=False)

    assert error_text(result) == "The network could not be read for its map. Try again later."


async def test_fails_when_the_result_file_is_about_another_client_by_then(
    client: McpClient, space: FakeSpace
) -> None:
    map_id = await map_id_of_a_finished_network(client, space)
    other = {**CLIENT, "client_id": "cw-zz99zz", "name": "Zed Other"}
    space.files = {"cont_1": json.dumps({**RESULT_FILE, "client": other})}

    result = await client.call_tool("show_network", {"map_id": map_id}, raise_on_error=False)

    assert error_text(result) == "The network could not be read for its map. Try again later."


async def test_names_its_app_and_serves_it(client: McpClient) -> None:
    [tool] = [tool for tool in await client.list_tools() if tool.name == "show_network"]
    assert tool.meta is not None
    assert tool.meta["ui"] == {"resourceUri": APP_URI}

    (app,) = await client.read_resource(APP_URI)

    assert isinstance(app, TextResourceContents)
    assert app.mime_type == "text/html;profile=mcp-app"
