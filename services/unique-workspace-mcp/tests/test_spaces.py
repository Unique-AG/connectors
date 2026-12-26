import asyncio
from typing import cast

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.transports import FastMCPTransport
from fastmcp.exceptions import ToolError
from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]  # its signature takes dict[str, Any]
import httpx2
import pytest

from tests.conftest import CallTool
from tests.conftest import Json
from tests.fake_unique import FakeUnique
from tests.offline_server import build_server
from tests.offline_server import fake_space_settings
from tests.offline_server import SIGNED_IN
from unique_workspace_mcp import contexts
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.upstream import open_upstream
from unique_workspace_mcp.upstream import UpstreamSettings


class PollingClient(Client[FastMCPTransport]):
    """A client that does not know tasks."""

    _auto_internal_extensions: bool = False


async def space_tools(client: Client[FastMCPTransport]) -> list[str]:
    return [
        tool.name
        for tool in await client.list_tools()
        if tool.name.startswith("ask_") and tool.name != "ask_space"
    ]


@pytest.fixture
def research(unique: FakeUnique) -> str:
    return unique.add_space(
        "Équity Research!", explanation="Answers questions on\n listed companies."
    )


@pytest.fixture
def slow_server(
    unique: FakeUnique, upstream_settings: UpstreamSettings, persistence: Persistence
) -> FastMCP:
    """Stops waiting at once, against a space that never answers."""
    unique.answer_after = 1_000_000
    return build_server(
        upstream_settings,
        persistence,
        httpx2.MockTransport(unique),
        spaces=fake_space_settings().model_copy(update={"wait_seconds": 0, "poll_seconds": 0.01}),
    )


@pytest.mark.usefixtures("research")
async def test_a_space_is_a_tool_described_by_its_owner(
    client: Client[FastMCPTransport],
) -> None:
    tools = {tool.name: tool for tool in await client.list_tools()}
    (name,) = await space_tools(client)
    tool = tools[name]

    assert name.startswith("ask_equity_research_")
    assert tool.title == "Ask Équity Research!"
    assert "Answers questions on listed companies." in (tool.description or "")
    assert set(cast(Json, tool.input_schema["properties"])) == {"message", "chat_id"}
    assert tool.input_schema["required"] == ["message"]
    assert "space_id" in tools["ask_space"].input_schema["properties"]


async def test_offers_pinned_spaces_then_the_last_used_and_lists_the_rest(
    client: Client[FastMCPTransport], call_tool: CallTool, unique: FakeUnique
) -> None:
    _ = unique.add_space("Never used")
    _ = unique.add_space("Used", lastUsedAt="2026-12-01T10:00:00Z")
    _ = unique.add_space("Used before", lastUsedAt="2026-11-01T10:00:00Z")
    _ = unique.add_space("Pinned", isPinned=True)
    _ = unique.add_space("Unfinished", isDraft=True)

    names = [name.rpartition("_")[0] for name in await space_tools(client)]
    listed = cast(list[Json], (await call_tool("list_spaces"))["spaces"])

    assert names == ["ask_pinned", "ask_used", "ask_used_before"]
    assert [space["name"] for space in listed] == ["Pinned", "Used", "Used before", "Never used"]
    assert listed[-1]["tool"] is None


async def test_keeps_the_file_tools_when_the_spaces_cannot_be_listed(
    client: Client[FastMCPTransport], unique: FakeUnique
) -> None:
    unique.failing["GET /space"] = 500

    names = {tool.name for tool in await client.list_tools()}

    assert {"ls", "upload_file", "ask_space"} <= names


async def test_asks_the_space_behind_the_tool(
    client: Client[FastMCPTransport], call_tool: CallTool, unique: FakeUnique, *, research: str
) -> None:
    (name,) = await space_tools(client)

    reply = await call_tool(name, message="How did Q3 go?")

    assert (reply["status"], reply["answer"], reply["steps"]) == ("done", "Re: How did Q3 go?", 1)
    assert reply["sources"] == [{"number": 1, "title": "q3.pdf", "url": "https://example.com/q3"}]
    (chat,) = unique.sent("POST", "/space/chat")
    assert (chat["assistantId"], chat["visible"]) == (research, True)
    (sent,) = unique.sent("POST", "/space/message")
    assert (sent["assistantId"], sent["autoApproveElicitation"]) == (research, False)


async def test_goes_on_in_the_same_chat(
    client: Client[FastMCPTransport], call_tool: CallTool, unique: FakeUnique, *, research: str
) -> None:
    (name,) = await space_tools(client)
    first = await call_tool(name, message="One")

    second = await call_tool(
        "ask_space", space_id=research, message="Two", chat_id=first["chat_id"]
    )

    assert (second["chat_id"], second["answer"]) == (first["chat_id"], "Re: Two")
    assert len(unique.sent("POST", "/space/chat")) == 1


async def test_finds_a_space_by_its_name_or_its_description(
    call_tool: CallTool, unique: FakeUnique
) -> None:
    _ = unique.add_space("Alpha", explanation="Beta")

    async def found(query: str) -> int:
        return len(cast(list[Json], (await call_tool("list_spaces", query=query))["spaces"]))

    assert [await found(query) for query in ("alpha", "BETA", "Alpha Beta")] == [1, 1, 0]


async def test_says_when_a_space_is_gone(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="Call list_spaces"):
        await call_tool("ask_gone_12345678", message="Hello")


@pytest.mark.usefixtures("research")
async def test_a_space_runs_as_a_background_task_that_reports_its_progress(
    client: Client[FastMCPTransport], unique: FakeUnique
) -> None:
    unique.answer_after = 1_000_000
    (name,) = await space_tools(client)

    task = await call_tool_task(client, name, {"message": "Hello"})
    async with asyncio.timeout(10):
        while "Searching the reports" not in ((await task.status()).status_message or ""):
            await asyncio.sleep(0.02)
        ((chat_id, (question,)),) = unique.chats.items()
        ids = f"[chat_id: {chat_id}, message_id: {question['id']}]"
        assert ids in ((await task.status()).status_message or "")
        unique.answer_after = 0
        result = await task.result()

    assert result.structured_content is not None
    assert result.structured_content["answer"] == "Re: Hello"


@pytest.mark.usefixtures("research")
async def test_cancelling_the_task_stops_the_space(
    slow_server: FastMCP, unique: FakeUnique
) -> None:
    async with Client(slow_server) as client:
        (name,) = await space_tools(client)
        task = await call_tool_task(client, name, {"message": "Hello"})
        async with asyncio.timeout(10):
            while not unique.chats or not next(iter(unique.chats.values())):
                await asyncio.sleep(0.02)
            await task.cancel()
            while not unique.stopped:
                await asyncio.sleep(0.02)

    (question,) = next(iter(unique.chats.values()))
    assert unique.stopped == [question["id"]]


async def test_stops_a_message_cancelled_while_it_is_being_sent(
    unique: FakeUnique, upstream_settings: UpstreamSettings, *, research: str
) -> None:
    unique.held["POST /space/message"] = asyncio.Event()
    async with open_upstream(upstream_settings, httpx2.MockTransport(unique)) as upstreams:
        asking = asyncio.create_task(
            contexts.ask(
                upstreams.of(SIGNED_IN),
                space_id=research,
                message="Hello",
                chat_id=None,
                settings=fake_space_settings(),
            )
        )
        async with asyncio.timeout(10):
            while not unique.sent("POST", "/space/message"):
                await asyncio.sleep(0)
            _ = asking.cancel()
            await asyncio.sleep(0)
            unique.held["POST /space/message"].set()
            with pytest.raises(asyncio.CancelledError):
                _ = await asking

    (question,) = next(iter(unique.chats.values()))
    assert unique.stopped == [question["id"]]


async def test_gives_the_answer_to_the_message_that_was_asked(
    slow_server: FastMCP, *, research: str
) -> None:
    async with PollingClient(slow_server) as client:
        first = (
            await client.call_tool("ask_space", {"space_id": research, "message": "One"})
        ).structured_content
        assert first is not None
        ids = {key: first[key] for key in ("chat_id", "message_id")}
        _ = await client.call_tool(
            "ask_space", {"space_id": research, "message": "Two", "chat_id": ids["chat_id"]}
        )

        reply = (await client.call_tool("get_space_answer", ids)).structured_content

    assert reply is not None
    assert (reply["answer"], reply["message_id"]) == ("Re: One", ids["message_id"])


@pytest.mark.usefixtures("research")
async def test_a_client_without_tasks_gets_a_chat_to_check_on(
    slow_server: FastMCP, unique: FakeUnique
) -> None:
    async with PollingClient(slow_server) as client:
        (name,) = await space_tools(client)
        started = (await client.call_tool(name, {"message": "Hello"})).structured_content
        assert started is not None
        assert (started["status"], started["answer"]) == ("running", None)

        unique.answer_after = 0
        done = await client.call_tool("get_space_answer", {"chat_id": started["chat_id"]})

    assert done.structured_content is not None
    assert (done.structured_content["status"], done.structured_content["answer"]) == (
        "done",
        "Re: Hello",
    )
    assert len(unique.sent("POST", "/space/message")) == 1


async def test_says_when_there_is_no_such_chat(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="no chat chat_nope"):
        await call_tool("get_space_answer", chat_id="chat_nope")
