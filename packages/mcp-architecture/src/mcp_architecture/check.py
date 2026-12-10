"""The checks of what a client sees, which an MCP's `architecture` and `surface` poe tasks run in
its folder."""

import asyncio
import difflib
import importlib.util
import sys
import tomllib
from pathlib import Path
from typing import cast

from fastmcp import FastMCP

from mcp_architecture.settings import settings_showing_input_in_errors
from mcp_architecture.tool_coverage import untested_tools
from mcp_architecture.tools import (
    ServerFactory,
    masks_error_details,
    tool_surface,
    tools_with_a_root_combinator,
    undescribed_tools,
)

OFFLINE_SERVER = Path("tests") / "offline_server.py"
SNAPSHOT = Path("tests") / "tool_surface.generated.json"


def main(*, update: bool = False) -> None:
    """Exit with 1 when the MCP in the current folder breaks a rule. `update` writes the tool
    surface snapshot instead of comparing with it."""
    findings = asyncio.run(check_service(Path.cwd(), update=update))
    print("\n\n".join(findings) if findings else "Every architecture check passed.")
    sys.exit(1 if findings else 0)


def tool_coverage() -> None:
    """Exit with 1 when a tool the MCP in the current folder serves is called by no test. Run it
    after pytest, which records the calls."""
    findings = asyncio.run(_tool_coverage_findings(Path.cwd()))
    print("\n\n".join(findings) if findings else "Every tool is called by a test.")
    sys.exit(1 if findings else 0)


async def _tool_coverage_findings(root: Path) -> list[str]:
    factory = _offline_server(root / OFFLINE_SERVER)
    if factory is None:
        return [f"{OFFLINE_SERVER} has no `offline_server()`."]
    async with factory() as server:
        return await untested_tools(server, root)


async def check_service(root: Path, *, update: bool = False) -> list[str]:
    """Each way the MCP at `root` breaks a rule, as a message that says how to fix it.

    The server comes from `offline_server()` in `tests/offline_server.py`, an async context
    manager that builds it with fakes in place of the upstream and the stores.
    """
    pyproject = cast(
        dict[str, dict[str, object]], tomllib.loads((root / "pyproject.toml").read_text())
    )
    package = str(pyproject["project"]["name"]).replace("-", "_")
    findings: list[str] = []
    factory = _offline_server(root / OFFLINE_SERVER)
    if factory is None:
        findings.append(
            f"{OFFLINE_SERVER} has no `offline_server()`: the checks list the tools of the server "
            "it builds."
        )
    else:
        async with factory() as server:
            findings.extend(await _server_findings(server))
            findings.extend(_snapshot_findings(root / SNAPSHOT, await tool_surface(server), update))
        if not await masks_error_details(factory):
            findings.append("Create the server with mask_error_details=True.")
    shown = settings_showing_input_in_errors(package)
    if shown:
        findings.append(f"Build the model_config of these with mcp_configs.shared_config: {shown}")
    return findings


def _offline_server(path: Path) -> ServerFactory | None:
    """Loaded from its file, so a `tests` package already imported cannot stand in for it."""
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("mcp_architecture_offline_server", path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    factory: object = getattr(module, "offline_server", None)
    return cast(ServerFactory, factory) if callable(factory) else None


async def _server_findings(server: FastMCP) -> list[str]:
    findings: list[str] = []
    if missing := await undescribed_tools(server):
        findings.append(f"Give these a docstring or a Field(description=...): {missing}")
    if combined := await tools_with_a_root_combinator(server):
        findings.append(
            f"Some clients reject these tools, make their input a plain object: {combined}"
        )
    return findings


def _snapshot_findings(snapshot: Path, surface: str, update: bool) -> list[str]:
    if update:
        snapshot.write_text(surface)
        return []
    if not snapshot.is_file():
        return [f"{SNAPSHOT} is missing. Run `uv run poe surface`."]
    recorded = snapshot.read_text()
    if recorded == surface:
        return []
    diff = difflib.unified_diff(
        recorded.splitlines(keepends=True),
        surface.splitlines(keepends=True),
        fromfile=str(SNAPSHOT),
        tofile="served",
    )
    return [
        f"What a client sees no longer matches {SNAPSHOT}. If you meant the change, run "
        f"`uv run poe surface` and commit it.\n{''.join(diff)}"
    ]
