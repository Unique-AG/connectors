import asyncio

from fastmcp import Client
from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]
from mcp_types import TextContent
from pydantic import AnyHttpUrl
import pytest

from referrals_mcp.contexts import Lead
from referrals_mcp.contexts import NetworkPeople
from scripts.serve_mock import MockSpace
from tests.calls import network
from tests.calls import news
from tests.calls import status
from tests.offline_server import build_server
from tests.offline_server import fake_upstream_settings
from tests.offline_server import PollingClient

NAMED = {"person": {"type": "name", "first_name": "Ada", "last_name": "Example", "location": "Zug"}}


@pytest.mark.parametrize(
    "api_url",
    ["http://unique-api.test", "https://gateway.example/public/chat"],
    ids=["in the cluster", "through the API gateway"],
)
async def test_answers_a_network_with_its_top_leads_and_keeps_everyone_on_file(
    api_url: str,
) -> None:
    upstream = fake_upstream_settings().model_copy(update={"api_url": AnyHttpUrl(api_url)})
    server = build_server(upstream, MockSpace(seconds=0).transport())
    async with PollingClient(server) as client:
        found = network(status(await client.call_tool("research_network", NAMED)))
        assert found.network_id is not None

        (content,) = (
            await client.call_tool("get_network_people", {"network_id": found.network_id})
        ).content
        assert isinstance(content, TextContent)
        everyone = NetworkPeople.model_validate_json(content.text)

    assert [lead.rank for lead in found.leads] == list(range(1, 11))
    assert found.people_left_out == 4
    assert everyone.client is not None
    assert everyone.client.name == "Ada Example"
    assert len(everyone.people) == 19
    assert {lead.network for lead in everyone.people} == {
        "business",
        "entrepreneurship",
        "education",
        "events",
        "other",
        "family",
    }


async def test_researches_a_lead_of_a_network_it_found() -> None:
    server = build_server(fake_upstream_settings(), MockSpace(seconds=0).transport())
    async with Client(server) as client:
        found = network(status(await client.call_tool("research_network", NAMED)))
        assert found.network_id is not None
        researched = network(
            status(
                await client.call_tool(
                    "research_lead", {"network_id": found.network_id, "lead": "cn-mock0000003"}
                )
            )
        )
        details = Lead.model_validate(
            (
                await client.call_tool(
                    "get_lead_details",
                    {"network_id": found.network_id, "lead_id": "cn-mock0000003"},
                )
            ).structured_content
        )

    assert researched.lead is not None
    assert researched.lead.name == "Mira Oakhart"
    assert researched.network_id is not None
    assert details.name == "Mira Oakhart"
    assert len(details.sources) == 2


async def test_answers_with_news_of_the_person_since_the_day_asked_for() -> None:
    server = build_server(fake_upstream_settings(), MockSpace(seconds=0).transport())
    async with Client(server) as client:
        result = await client.call_tool("research_news", {**NAMED, "since": "2026-10-01"})

    found = news(status(result))
    assert found.status == "done"
    assert found.since == "2026-10-01"
    assert "Ada Example" in found.narrative


async def test_takes_research_steps_before_it_answers() -> None:
    server = build_server(fake_upstream_settings(), MockSpace(seconds=3600).transport())
    async with PollingClient(server) as client:
        running = status(await client.call_tool("research_network", NAMED))

    assert running.status == "running"
    assert running.progress == "Researching the network: 1 step, 0 s so far."


async def test_a_task_s_status_message_counts_the_research_steps_as_they_come() -> None:
    now = [0.0]
    space = MockSpace(seconds=4, steps=4, clock=lambda: now[0])
    server = build_server(fake_upstream_settings(), space.transport())
    async with Client(server) as client:
        task = await call_tool_task(client, "research_network", NAMED)
        for expected in ["1 step", "2 steps", "3 steps", "4 steps"]:
            async with asyncio.timeout(10):
                while not (message := (await task.status()).status_message or "").startswith(
                    f"Researching the network: {expected}, "
                ):
                    await asyncio.sleep(0.01)
            now[0] += 1
        found = network(status(await task.result()))

    assert found.status == "done"
    assert message.startswith("Researching the network: 4 steps, ")
