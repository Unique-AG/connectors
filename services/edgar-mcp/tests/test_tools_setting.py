from pathlib import Path

from fastmcp import Client
import pytest

from edgar_mcp.mcp import server as server_module
from edgar_mcp.mcp import ToolsSettings
from edgar_mcp.persistence import Persistence
from tests.offline_server import build_server
from tests.offline_server import fake_upstream_settings
from tests.offline_server import tools_settings
from tests.offline_server import unanswered_upstream

TOOL_FILE = """
from fastmcp.tools import tool


@tool
def {name}() -> str:
    \"\"\"A tool.\"\"\"
    return "{name}"
"""


async def test_lists_only_the_tools_mcp_tools_names(
    persistence: Persistence, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("listed", "unlisted"):
        (tmp_path / f"{name}.py").write_text(TOOL_FILE.format(name=name))
    monkeypatch.setattr(server_module, "TOOLS_FOLDER", tmp_path)
    server = build_server(
        fake_upstream_settings(), persistence, unanswered_upstream(), tools=tools_settings("listed")
    )

    async with Client(server) as client:
        names = [tool.name for tool in await client.list_tools()]

    assert names == ["listed"]


async def test_warns_of_a_name_in_mcp_tools_that_no_tool_has(
    persistence: Persistence,
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    (tmp_path / "listed.py").write_text(TOOL_FILE.format(name="listed"))
    monkeypatch.setattr(server_module, "TOOLS_FOLDER", tmp_path)
    server = build_server(
        fake_upstream_settings(),
        persistence,
        unanswered_upstream(),
        tools=tools_settings("listed", "lsted"),
    )

    async with Client(server):
        pass

    warnings = [record for record in caplog.records if record.levelname == "WARNING"]
    assert [(record.getMessage(), record.__dict__["tools"]) for record in warnings] == [
        ("MCP_TOOLS names tools this server does not have", ["lsted"])
    ]


def test_reads_mcp_tools_as_a_comma_separated_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_TOOLS", "find_company, list_filings,,get_filing")

    settings = ToolsSettings(_env_file=None)  # pyright: ignore[reportCallIssue]

    assert settings.tools == {"find_company", "list_filings", "get_filing"}


def test_enables_the_core_tools_without_mcp_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_TOOLS", raising=False)

    settings = ToolsSettings(_env_file=None)  # pyright: ignore[reportCallIssue]

    assert settings.tools == {
        "find_company",
        "list_filings",
        "find_metrics",
        "get_financials",
        "get_filing",
    }
