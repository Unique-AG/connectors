"""main() must load .env into os.environ for non-Settings consumers."""

import os
from unittest.mock import MagicMock, patch

import pytest
from fastmcp import FastMCP

from kb_mcp.main import main
from kb_mcp.tools.upload_file import upload_file

pytestmark = pytest.mark.ai


def test_env_file_reaches_process_env_for_non_settings_consumers(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "LOG_LEVEL=debug\nOTEL_TRACES_EXPORTER=console\n"
        "UNIQUE_API_BASE_URL=http://unique-api.internal\n"
    )
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("OTEL_TRACES_EXPORTER", raising=False)
    monkeypatch.delenv("UNIQUE_API_BASE_URL", raising=False)
    monkeypatch.setattr("kb_mcp.main.ENV_FILE", env_file)

    with (
        patch("kb_mcp.main.configure_observability"),
        patch("kb_mcp.main.start_memory_trimmer"),
        patch("kb_mcp.main.install_pooled_http_client"),
        patch("kb_mcp.main.build_auth", return_value=MagicMock()),
        patch("kb_mcp.main.FastMCP") as mock_fastmcp,
    ):
        mock_fastmcp.return_value.run = MagicMock()
        main()

    assert os.environ["LOG_LEVEL"] == "debug"
    assert os.environ["OTEL_TRACES_EXPORTER"] == "console"
    assert os.environ["UNIQUE_API_BASE_URL"] == "http://unique-api.internal"


def test_no_env_file_resolved_skips_load_dotenv_entirely(monkeypatch):
    """load_dotenv(None) falls back to its own find_dotenv() search and could
    load an unrelated .env (e.g. a monorepo root file) — when Settings
    resolved no file, main() must not call load_dotenv at all."""
    monkeypatch.setattr("kb_mcp.main.ENV_FILE", None)

    with (
        patch("kb_mcp.main.load_dotenv") as mock_load_dotenv,
        patch("kb_mcp.main.configure_observability"),
        patch("kb_mcp.main.start_memory_trimmer"),
        patch("kb_mcp.main.install_pooled_http_client"),
        patch("kb_mcp.main.build_auth", return_value=MagicMock()),
        patch("kb_mcp.main.FastMCP") as mock_fastmcp,
    ):
        mock_fastmcp.return_value.run = MagicMock()
        main()

    mock_load_dotenv.assert_not_called()


def test_apply_enabled_tools_disables_hidden_names(monkeypatch):
    from kb_mcp.main import apply_enabled_tools
    from kb_mcp.settings import get_settings

    monkeypatch.setenv("KB_MCP_ENABLED_TOOLS", "search,read_file")
    get_settings.cache_clear()
    mcp = MagicMock()
    apply_enabled_tools(mcp, get_settings())
    mcp.disable.assert_called_once_with(
        names={"content_tree", "content_metadata", "upload_file"},
        components={"tool"},
    )


def test_skill_required_tools_are_known_tool_names():
    from kb_mcp.main import _SKILL_REQUIRED_TOOLS
    from kb_mcp.settings import KNOWN_MCP_TOOLS

    assert _SKILL_REQUIRED_TOOLS <= KNOWN_MCP_TOOLS


def test_skill_tools_fully_enabled_requires_every_tool_the_skill_uses(monkeypatch):
    from kb_mcp.main import skill_tools_fully_enabled
    from kb_mcp.settings import get_settings

    monkeypatch.setenv("KB_MCP_ENABLED_TOOLS", "search,read_file")
    get_settings.cache_clear()
    assert skill_tools_fully_enabled(get_settings()) is False

    monkeypatch.delenv("KB_MCP_ENABLED_TOOLS")
    get_settings.cache_clear()
    assert skill_tools_fully_enabled(get_settings()) is True


def test_server_instructions_points_at_the_skill_only_when_available():
    from kb_mcp.common.references import SERVER_INSTRUCTIONS_SKILL_POINTER
    from kb_mcp.main import server_instructions

    assert SERVER_INSTRUCTIONS_SKILL_POINTER in server_instructions(True)
    assert SERVER_INSTRUCTIONS_SKILL_POINTER not in server_instructions(False)


async def test_upload_file_is_hidden_unless_enabled(monkeypatch):
    from kb_mcp.main import apply_enabled_tools
    from kb_mcp.settings import get_settings

    monkeypatch.delenv("KB_MCP_ENABLED_TOOLS", raising=False)
    mcp = FastMCP("kb-mcp-test")
    mcp.add_tool(upload_file)
    apply_enabled_tools(mcp, get_settings())

    assert await mcp.list_tools() == []


@pytest.mark.parametrize(("tools", "registered"), [("search", 0), ("upload_file", 1)])
def test_files_extension_follows_upload_file(monkeypatch, tools, registered):
    from kb_mcp.main import add_files_extension
    from kb_mcp.settings import get_settings

    monkeypatch.setenv("KB_MCP_ENABLED_TOOLS", tools)
    monkeypatch.setenv("KB_MCP_FILE_STREAM_URL", "http://ingestion.test/stream")
    get_settings.cache_clear()
    mcp = MagicMock()
    add_files_extension(mcp, get_settings())

    assert mcp.add_extension.call_count == registered
