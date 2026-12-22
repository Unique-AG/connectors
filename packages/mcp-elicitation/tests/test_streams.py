"""Up to 2025-11-25 a question rides a Streamable HTTP stream. Which one decides who sees it."""

import asyncio
import json
from collections.abc import AsyncGenerator
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal
from typing import cast

import httpx
import pytest
import uvicorn

from tests.server import Mailbox
from tests.server import build_server

type Message = dict[str, object]
type Stream = Literal["get", "post"]

_PROTOCOL = "2025-11-25"
_SSE = {"Accept": "application/json, text/event-stream"}


@asynccontextmanager
async def _serving(mailbox: Mailbox) -> AsyncGenerator[str]:
    server = uvicorn.Server(
        uvicorn.Config(build_server(mailbox).http_app(), port=0, log_level="warning")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    [listener] = server.servers
    port = cast("tuple[str, int]", listener.sockets[0].getsockname())[1]
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        await task


async def _messages(response: httpx.Response) -> AsyncIterator[Message]:
    async for line in response.aiter_lines():
        if line.startswith("data: "):
            yield cast("Message", json.loads(line.removeprefix("data: ")))


async def _connect(http: httpx.AsyncClient, url: str, client_name: str) -> dict[str, str]:
    initialize: Message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": _PROTOCOL,
            "capabilities": {"elicitation": {"form": {}}},
            "clientInfo": {"name": client_name, "version": "1.0.0"},
        },
    }
    response = await http.post(url, json=initialize, headers=_SSE)
    headers = {
        **_SSE,
        "mcp-session-id": response.headers["mcp-session-id"],
        "mcp-protocol-version": _PROTOCOL,
    }
    initialized = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    _ = await http.post(url, json=initialized, headers=headers)
    return headers


async def _asked_on(client_name: str) -> tuple[Stream, Message, Mailbox]:
    """Call a tool that asks with a GET stream open; decline, and say where the question came."""
    mailbox = Mailbox()
    async with _serving(mailbox) as url, httpx.AsyncClient(timeout=10) as http:
        headers = await _connect(http, url, client_name)
        questions: asyncio.Queue[tuple[Stream, Message]] = asyncio.Queue()

        async def watch(stream: Stream, response: httpx.Response) -> Message | None:
            async for message in _messages(response):
                if message.get("method") == "elicitation/create":
                    await questions.put((stream, message))
                elif message.get("id") == 2:
                    return message
            return None

        get_stream = {**headers, "Accept": "text/event-stream"}
        async with http.stream("GET", url, headers=get_stream) as standalone:
            watching_get = asyncio.create_task(watch("get", standalone))
            call: Message = {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "delete_rule", "arguments": {}},
            }
            async with http.stream("POST", url, json=call, headers=headers) as call_stream:
                watching_post = asyncio.create_task(watch("post", call_stream))
                stream, question = await asyncio.wait_for(questions.get(), timeout=5)
                answer = {"jsonrpc": "2.0", "id": question["id"], "result": {"action": "decline"}}
                _ = await http.post(url, json=answer, headers=headers)
                result = await asyncio.wait_for(watching_post, timeout=5)
            _ = watching_get.cancel()
        return stream, cast("Message", result), mailbox


@pytest.mark.parametrize(
    ("client_name", "expected"),
    [("cursor-vscode", "get"), ("mcp-hub", "post"), ("claude-code", "post")],
)
async def test_the_question_rides_the_stream_the_client_shows_it_from(
    client_name: str, expected: Stream
) -> None:
    stream, result, mailbox = await _asked_on(client_name)

    assert stream == expected
    assert cast("dict[str, object]", result["result"])["isError"] is True
    assert mailbox.deleted == []
