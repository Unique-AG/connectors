"""Plays node-chat against the real upload_file tool: `uv run python scripts/demo_upload_file.py`.

Only the Unique login and API calls are faked. Nothing leaves this machine.
"""

import asyncio
import base64
import hashlib
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import uvicorn
from fastmcp import Client, FastMCP
from key_value.aio.stores.memory import MemoryStore
from mcp.types import ElicitResult
from mcp_configs import ElicitationSettings
from mcp_elicitation import create_request_state_security
from mcp_files import FilesExtension
from pydantic import HttpUrl
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import ASGIApp

from kb_mcp.tools.upload_file import upload_file

_TOOL = "kb_mcp.tools.upload_file.tool"
_ETAG = '"v1"'
# The stream route tells files apart by the key alone.
_FILES = {
    "key-1": b"numbers for the 2025 session connection\n",
    "key-2": b"numbers for the stateless connection\n",
}
_requests: list[str] = []
# What Unique holds, by folder and key: the title and every version of the bytes.
_rows: dict[tuple[str, str], dict[str, Any]] = {}


async def _stream(request: Request) -> Response:
    """Stand-in for node-ingestion's stream route."""
    key = request.query_params.get("key", "")
    _requests.append(key)
    if key not in _FILES:
        return Response(status_code=404)
    if request.headers.get("if-match") != _ETAG:
        return Response(status_code=412)
    return Response(_FILES[key])


def _upsert(**kwargs: Any) -> MagicMock:
    where = (kwargs["scopeId"], kwargs["input"]["key"])
    row = _rows.setdefault(where, {"versions": []})
    row["title"] = kwargs["input"]["title"]
    url = f"blob://{where[0]}/{where[1]}"
    return MagicMock(
        id=f"cont_{list(_rows).index(where) + 1}", writeUrl=url, readUrl=url
    )


def _put(url: str, *, data: Any, **_: Any) -> MagicMock:
    folder, key = url.removeprefix("blob://").split("/", 1)
    _rows[folder, key]["versions"].append(data.read())
    return MagicMock(status_code=201)


async def _answer(message: str, *_: object) -> ElicitResult:
    print(f"  asked: {message} -> Replace the file")
    return ElicitResult(action="accept", content={"answer": "confirm"})


async def _search(*, where: dict[str, Any], **_: Any) -> list[MagicMock]:
    name = where["OR"][0]["key"]["equals"]
    return [
        MagicMock(
            id=f"cont_{number}",
            key=key,
            title=row["title"],
            url=None,
            ingestion_state="FINISHED",
        )
        for number, ((folder, key), row) in enumerate(_rows.items(), start=1)
        if folder == where["ownerId"]["equals"] and name in (key, row["title"])
    ]


@asynccontextmanager
async def _serve(app: ASGIApp) -> AsyncGenerator[str]:
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="critical"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        await task


async def _call(
    mcp_url: str, mode: str, name: str, key: str, link: str, replace: bool = False
) -> None:
    """One tools/call as node-chat would send it: metadata in the arguments, link in `_meta`."""
    body = _FILES[key]
    digest = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode()
    file = {
        "id": key,
        "name": name,
        "mimeType": "application/octet-stream",
        "size": len(body),
        "digest": {"algorithm": "sha-256", "value": digest.rstrip("=")},
    }
    upload = {"fileId": key, "url": link, "headers": {"If-Match": _ETAG}}
    async with Client(mcp_url, mode=mode, elicitation_handler=_answer) as client:
        result = await client.call_tool(
            "upload_file",
            {"file": file, "folder_path": "/Reports", "replace": replace},
            meta={"unique.app/files": {"uploads": [upload]}},
            raise_on_error=False,
        )
        print(f"\n[{mode} -> {client.protocol_version}] {name}")
    text = result.content[0].text
    if text.startswith("{"):
        record = json.loads(text)
        text = f"{record['text']}\n  link: {record['url']}"
    print(f"  is_error={bool(result.is_error)}: {text}")


async def main() -> None:
    routes = [Route("/stream", _stream)]
    async with _serve(Starlette(routes=routes)) as ingestion:
        stream_url = f"{ingestion}/stream"
        mcp = FastMCP(
            "kb-mcp-demo",
            mask_error_details=True,
            request_state_security=create_request_state_security(ElicitationSettings()),
        )
        mcp.add_extension(FilesExtension(HttpUrl(stream_url)))
        mcp.add_tool(upload_file)
        async with _serve(mcp.http_app()) as base:
            for mode, key in (("legacy", "key-1"), ("2026-07-28", "key-2")):
                name = f"report-{key}.txt"
                link = f"{stream_url}?key={key}"
                await _call(f"{base}/mcp", mode, name, key, link)
                await _call(f"{base}/mcp", mode, name, key, link)
                await _call(f"{base}/mcp", mode, name, key, link, replace=True)
                for (folder, stored_key), row in _rows.items():
                    if row["title"] == name:
                        print(
                            f"  {folder} {stored_key}: {len(row['versions'])} versions"
                        )
                        print(f"  latest: {row['versions'][-1]!r}")

            before = (len(_requests), len(_rows))
            await _call(f"{base}/mcp", "2026-07-28", "setup.exe", "key-1", link)
            unchanged = before == (len(_requests), len(_rows))
            print(f"  no download and nothing stored: {unchanged}")


if __name__ == "__main__":
    with (
        patch(
            f"{_TOOL}.get_unique_settings_async",
            AsyncMock(return_value=MagicMock()),
        ),
        patch(f"{_TOOL}.correlation_id", return_value="demo"),
        patch(
            f"{_TOOL}.get_settings",
            return_value=MagicMock(
                frontend_base_url_str=lambda: "https://unique.example.invalid"
            ),
        ),
        patch(
            f"{_TOOL}.unique_sdk.Folder.get_info_async",
            AsyncMock(return_value={"id": "scope_reports", "name": "Reports"}),
        ),
        patch(f"{_TOOL}.search_contents_async", _search),
        patch(f"{_TOOL}.unique_sdk.Content.upsert", _upsert),
        patch(f"{_TOOL}.requests.put", _put),
        patch(
            f"{_TOOL}.unique_sdk.Folder.get_folder_path_async",
            AsyncMock(return_value={"folderPath": "/Reports"}),
        ),
        patch("kb_mcp.elicitation.get_settings"),
        patch("kb_mcp.elicitation.build_storage", return_value=MemoryStore()),
    ):
        asyncio.run(main())
