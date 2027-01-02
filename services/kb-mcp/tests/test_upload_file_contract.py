"""The fixtures are shared with the chat client's tests, so change both together."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from fastmcp import Client, FastMCP
from mcp.types import TextContent
from unique_sdk import InvalidRequestError

from kb_mcp.main import add_files_extension
from kb_mcp.settings import get_settings
from kb_mcp.tools.upload_file import upload_file

_FIXTURES = Path(__file__).parent / "fixtures"
_TOOL = "kb_mcp.tools.upload_file.tool"


def _fixture(name: str) -> dict:
    return json.loads((_FIXTURES / f"upload-file.{name}.json").read_text())


async def test_publishes_the_agreed_tool():
    mcp = FastMCP("kb-mcp-test")
    mcp.add_tool(upload_file)
    async with Client(mcp) as client:
        (tool,) = await client.list_tools()

    key = "unique.app/context-requirements"
    assert tool.meta is not None
    assert {
        "name": tool.name,
        "inputSchema": tool.input_schema,
        "_meta": {key: tool.meta[key]},
    } == _fixture("tool")


async def test_accepts_the_agreed_call(monkeypatch):
    monkeypatch.setenv("KB_MCP_ENABLED_TOOLS", "upload_file")
    monkeypatch.setenv("KB_MCP_FILE_STREAM_URL", "http://localhost:8091/scoped/stream")
    get_settings.cache_clear()
    monkeypatch.setattr(
        f"{_TOOL}.get_unique_settings_async", AsyncMock(return_value=MagicMock())
    )
    monkeypatch.setattr(f"{_TOOL}.correlation_id", lambda *_: "cid")
    # The folder lookup is the first call to Unique: reaching it means the file passed.
    monkeypatch.setattr(
        f"{_TOOL}.unique_sdk.Folder.get_info_async",
        AsyncMock(side_effect=InvalidRequestError("none", "folderPath")),
    )
    mcp = FastMCP("kb-mcp-test", mask_error_details=True)
    add_files_extension(mcp, get_settings())
    mcp.add_tool(upload_file)
    call = _fixture("call")

    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_file", call["arguments"], meta=call["_meta"], raise_on_error=False
        )

    (block,) = result.content
    assert isinstance(block, TextContent)
    assert "No folder found at '/Reports/2026'" in block.text
