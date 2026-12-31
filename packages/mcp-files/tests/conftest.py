import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from dataclasses import field
from typing import Annotated
from typing import cast

import pytest
import pytest_asyncio
import uvicorn
from fastmcp import FastMCP
from mcp.client.client import Client
from mcp.types import TextContent
from pydantic import Field
from pydantic import HttpUrl
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import ASGIApp

from mcp_files import FileInput
from mcp_files import FilesExtension
from mcp_files import fetch_file
from mcp_files import file_schema

BODY = b"quarterly numbers"


@dataclass
class Ingestion:
    """A stand-in for node-ingestion's stream route."""

    url: str = ""
    body: bytes = BODY
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict[str, str])
    requests: list[Request] = field(default_factory=list[Request])

    async def answer(self, request: Request) -> Response:
        self.requests.append(request)
        return Response(self.body, status_code=self.status, headers=self.headers)


@dataclass
class Connector:
    url: str
    ran: list[str]
    mode: str

    async def call(self, file: object, meta: object = None) -> tuple[bool, str]:
        arguments = {} if file is None else {"file": file}
        async with Client(self.url, mode=self.mode) as client:
            result = await client.call_tool(
                "receive", arguments, meta=None if meta is None else {"unique.app/files": meta}
            )
        first = cast("TextContent", result.content[0])
        return bool(result.is_error), first.text


@asynccontextmanager
async def serve(app: ASGIApp) -> AsyncGenerator[str]:
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="critical"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = cast("int", server.servers[0].sockets[0].getsockname()[1])
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


@pytest_asyncio.fixture
async def ingestion() -> AsyncGenerator[Ingestion]:
    fake = Ingestion()
    routes = [Route("/{path:path}", fake.answer)]
    async with serve(Starlette(routes=routes)) as base:
        fake.url = f"{base}/scoped/stream"
        yield fake


@pytest_asyncio.fixture(params=["legacy", "2026-07-28"])
async def connector(
    request: pytest.FixtureRequest, ingestion: Ingestion
) -> AsyncGenerator[Connector]:
    ran: list[str] = []
    mcp = FastMCP("files-test", mask_error_details=True)
    mcp.add_extension(FilesExtension(HttpUrl(ingestion.url)))

    @mcp.tool
    async def receive(
        file: Annotated[
            FileInput,
            Field(json_schema_extra=file_schema(max_size=1_000, accept=(".pdf", "text/*"))),
        ],
    ) -> str:
        ran.append(file.id)
        async with fetch_file(file) as path:
            return path.read_bytes().decode()

    async with serve(mcp.http_app()) as base:
        yield Connector(f"{base}/mcp", ran, cast("str", request.param))
