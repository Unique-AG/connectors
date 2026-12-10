"""Which tools the MCP's own tests call, and which the server lists that they never do.

A pytest plugin, loaded by the `pytest11` entry point of this package, records the name of each
tool a test calls through a FastMCP `Client` into a file. `poe architecture` runs after pytest,
outside it, and compares that file with the tools the offline server lists.
"""

import json
import tomllib
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import cast, final

import pytest
from fastmcp import FastMCP
from fastmcp.client import Client
from fastmcp.server.providers.openapi import OpenAPITool

CALLED_TOOLS = Path(".pytest_cache") / "mcp_architecture_called_tools.json"
UNTESTED_TOOLS_KEY = "untested-tools"


def pytest_configure(config: pytest.Config) -> None:
    if (config.rootpath / "tests" / "offline_server.py").is_file():
        recorder = _ToolCallRecorder(config.rootpath / CALLED_TOOLS)
        config.pluginmanager.register(recorder, "mcp_architecture_tool_call_recorder")


@final
class _ToolCallRecorder:
    def __init__(self, path: Path) -> None:
        self._path: Path = path
        self._called: set[str] = set()
        self._patch: pytest.MonkeyPatch = pytest.MonkeyPatch()

    def pytest_sessionstart(self) -> None:
        original = cast(Callable[..., Awaitable[object]], getattr(Client, "call_tool_mcp"))  # noqa: B009
        called = self._called

        async def recording_call_tool_mcp(
            client: object, name: str, *args: object, **kwargs: object
        ) -> object:
            called.add(name)
            return await original(client, name, *args, **kwargs)

        self._patch.setattr(Client, "call_tool_mcp", recording_call_tool_mcp)

    def pytest_sessionfinish(self) -> None:
        self._patch.undo()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(sorted(self._called)))


async def untested_tools(server: FastMCP, root: Path) -> list[str]:
    """Each way the MCP at `root` leaves a tool its server lists without a test that calls it,
    as a message that says how to fix it.

    A tool served straight from an OpenAPI spec is exempt: the spec describes it and a test of
    each would only repeat the spec. A tool in `untested-tools` of `[tool.mcp-architecture]` is
    accepted, until a test calls it or the server stops listing it, when the entry has to go.
    """
    if not (root / CALLED_TOOLS).is_file():
        return [f"{CALLED_TOOLS} is missing. Run `uv run pytest` before `uv run poe architecture`."]
    called = set(cast(list[str], json.loads((root / CALLED_TOOLS).read_text())))
    listed = {tool.name for tool in await server.list_tools() if not isinstance(tool, OpenAPITool)}
    accepted = _accepted(root)
    findings: list[str] = []
    if uncalled := sorted(listed - called - accepted):
        findings.append(
            f"No test calls these tools through a FastMCP Client: {uncalled}. Add a test that "
            "calls each, as the other tool tests do."
        )
    if now_called := sorted(accepted & called):
        findings.append(
            f"A test calls these tools now: remove them from {UNTESTED_TOOLS_KEY} in "
            f"[tool.mcp-architecture] of pyproject.toml: {now_called}"
        )
    if unlisted := sorted(accepted - listed):
        findings.append(
            f"The server lists none of these tools: remove them from {UNTESTED_TOOLS_KEY} in "
            f"[tool.mcp-architecture] of pyproject.toml: {unlisted}"
        )
    return findings


def _accepted(root: Path) -> set[str]:
    pyproject = tomllib.loads((root / "pyproject.toml").read_text())
    section = cast(dict[str, object], pyproject.get("tool", {})).get("mcp-architecture", {})
    return set(cast(list[str], cast(dict[str, object], section).get(UNTESTED_TOOLS_KEY, [])))
