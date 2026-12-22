"""An elicitation from Morningstar's MCP server, over real sockets: a stream that waits for the
user's answer cannot run over an in-process transport, which reads a response whole.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import socket
from typing import cast, override

from fastmcp import Client
from fastmcp.server.http import StarletteWithLifespan
import httpx2
from mcp_configs import ServerSettings
from pydantic import AnyHttpUrl
import uvicorn

from morningstar_mcp.mcp import http_app
from tests.fake_morningstar import FakeMorningstar
from tests.fake_morningstar import MCP_HOST
from tests.fake_morningstar import mcp_server
from tests.offline_server import build_server
from tests.offline_server import fake_upstream_settings
from tests.offline_server import open_fake_persistence
from tests.test_auth import sign_in


class OverSocket(FakeMorningstar):
    """Morningstar's token endpoint as the fake answers it, and its MCP server on a port of its
    own, with sessions, as Morningstar would need them to elicit.
    """

    def __init__(self, port: int) -> None:
        super().__init__()
        self.mcp_app: StarletteWithLifespan = mcp_server().http_app()
        self._port: int = port
        self._socket: httpx2.AsyncHTTPTransport = httpx2.AsyncHTTPTransport()

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.host != MCP_HOST:
            return await super().handle_async_request(request)
        request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=self._port)
        request.headers["host"] = f"127.0.0.1:{self._port}"
        return await self._socket.handle_async_request(request)


def bound_socket() -> socket.socket:
    """A socket on a free port, held until the server that serves on it starts."""
    bound = socket.socket()
    bound.bind(("127.0.0.1", 0))
    return bound


def port_of(bound: socket.socket) -> int:
    return cast(tuple[str, int], bound.getsockname())[1]


@asynccontextmanager
async def listening(app: StarletteWithLifespan, bound: socket.socket) -> AsyncGenerator[None]:
    server = uvicorn.Server(uvicorn.Config(app, log_config=None))
    task = asyncio.create_task(server.serve(sockets=[bound]))
    while not server.started:
        await asyncio.sleep(0.01)
    try:
        yield
    finally:
        server.should_exit = True
        await task


async def confirm_order(*, stateful: bool) -> tuple[list[str], str]:
    """The questions the user was asked and the call's text, when they confirm an order."""
    asked: list[str] = []

    async def answer(message: str, *_: object) -> bool:
        asked.append(message)
        return True

    upstream_socket, server_socket = bound_socket(), bound_socket()
    port = port_of(server_socket)
    settings = ServerSettings(
        host="127.0.0.1",
        port=port,
        mcp_base_url=AnyHttpUrl(f"http://127.0.0.1:{port}"),
        mcp_allowed_origins=[AnyHttpUrl("http://localhost:6274")],
    )
    morningstar = OverSocket(port_of(upstream_socket))
    async with open_fake_persistence() as persistence:
        server = build_server(fake_upstream_settings(), persistence, morningstar)
        async with (
            listening(morningstar.mcp_app, upstream_socket),
            listening(http_app(server, settings, stateful=stateful), server_socket),
            httpx2.AsyncClient(base_url=settings.base_url) as http,
        ):
            tokens = await sign_in(http, "ada")
            async with Client(
                f"{settings.base_url}/mcp",
                auth=str(tokens["access_token"]),
                elicitation_handler=answer,
                mode="legacy",
                timeout=20,
            ) as mcp:
                result = await mcp.call_tool("confirm_order", {}, raise_on_error=False)
    return asked, cast(str, getattr(result.content[0], "text", ""))


async def test_a_stateful_server_passes_morningstars_question_to_the_user() -> None:
    asked, text = await confirm_order(stateful=True)

    assert asked == ["Place the order?"]
    assert text == "ada answered accept"


async def test_a_stateless_server_fails_the_call_that_asks_the_user() -> None:
    asked, text = await confirm_order(stateful=False)

    assert asked == []
    assert "Elicitation not supported" in text
