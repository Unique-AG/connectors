import asyncio

from fastmcp import Client
from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]
from pydantic import AnyHttpUrl
import pytest

from referrals_mcp.contexts import NetworkMap
from scripts.serve_mock import MockSpace
from tests.offline_server import build_server
from tests.offline_server import fake_report_settings
from tests.offline_server import fake_upstream_settings
from tests.offline_server import PollingClient
from tests.test_networks import network
from tests.test_research_person import status

PERSON = {"first_name": "Ada", "last_name": "Example", "location": "Zug"}
NAMED = {"person": {"type": "name", **PERSON}}


@pytest.mark.parametrize(
    "api_url",
    ["http://unique-api.test", "https://gateway.example/public/chat"],
    ids=["in the cluster", "through the API gateway"],
)
async def test_answers_a_network_with_a_map_of_its_fictional_people(api_url: str) -> None:
    upstream = fake_upstream_settings().model_copy(update={"api_url": AnyHttpUrl(api_url)})
    server = build_server(upstream, fake_report_settings(), MockSpace(seconds=0).transport())
    async with PollingClient(server) as client:
        found = network(status(await client.call_tool("research_network", NAMED)))
        assert found.map_id is not None

        shown = NetworkMap.model_validate(
            (await client.call_tool("show_network", {"map_id": found.map_id})).structured_content
        )

    assert shown.client is not None
    assert shown.client.name == "Ada Example"
    assert len(shown.leads) == 19
    assert [lead.rank for lead in shown.leads[:3]] == [1, 2, 3]
    assert {lead.network for lead in shown.leads} == {
        "business",
        "entrepreneurship",
        "education",
        "events",
        "other",
        "family",
    }


async def test_answers_a_lead_and_a_report() -> None:
    server = build_server(
        fake_upstream_settings(), fake_report_settings(), MockSpace(seconds=0).transport()
    )
    async with Client(server) as client:
        lead = network(
            status(
                await client.call_tool(
                    "research_lead", {"client_id": "cw-mock01", "lead": "Mira Oakhart"}
                )
            )
        )
        report = status(await client.call_tool("research_person", PERSON))

    assert [one.name for one in lead.leads] == ["Mira Oakhart"]
    assert report.report is not None


async def test_takes_research_steps_before_it_answers() -> None:
    server = build_server(
        fake_upstream_settings(), fake_report_settings(), MockSpace(seconds=3600).transport()
    )
    async with PollingClient(server) as client:
        running = status(await client.call_tool("research_network", NAMED))

    assert running.status == "running"
    assert running.progress == "Researching the network: 1 step, 0 s so far."


async def test_a_task_s_status_message_counts_the_research_steps_as_they_come() -> None:
    server = build_server(
        fake_upstream_settings(), fake_report_settings(), MockSpace(seconds=1, steps=4).transport()
    )
    async with Client(server) as client:
        task = await call_tool_task(client, "research_network", NAMED)
        seen: list[str] = []
        async with asyncio.timeout(10):
            while (now := await task.status()).status == "working":
                if now.status_message and now.status_message not in seen:
                    seen.append(now.status_message)
                await asyncio.sleep(0.02)
        found = network(status(await task.result()))

    assert found.status == "done"
    steps = [message.split(": ")[1].split(",")[0] for message in seen]
    assert steps[0] == "1 step"
    assert len(set(steps)) >= 3
    assert all(message.startswith("Researching the network: ") for message in seen)
