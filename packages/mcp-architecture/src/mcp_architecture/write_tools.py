"""The tools that change something upstream: every tool sets its four hints, and each write tool
is listed in the MCP's `pyproject.toml`, where a reviewer reads them."""

from typing import cast

from fastmcp import Client, FastMCP
from mcp_types import Tool

_HINTS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")

type _Table = dict[str, object]


async def write_tool_findings(server: FastMCP, pyproject: dict[str, _Table]) -> list[str]:
    """Each way the tools of `server` break the write-tool rules, as a message that says how to
    fix it. `pyproject` is the MCP's parsed `pyproject.toml`.

    A tool is a write tool unless it sets `readOnlyHint` to true, which is also the protocol's
    default for a tool that sets nothing. A tool served from an OpenAPI spec is checked like any
    other, as the client lists it.
    """
    config = cast(_Table, pyproject.get("tool", {}).get("mcp-architecture", {}))
    listed = _names(config, "write-tools")
    unset_allowed = _names(config, "unset-hints")
    async with Client(server) as client:
        tools = await client.list_tools()

    unset = {tool.name: hints for tool in tools if (hints := _unset_hints(tool))}
    writes = {tool.name for tool in tools if _annotation(tool, "readOnlyHint") is not True}
    findings: list[str] = []
    if new := sorted(set(unset) - unset_allowed):
        findings.append(
            "Set readOnlyHint, destructiveHint, idempotentHint and openWorldHint on every tool, "
            "none is left to the protocol default. In `ToolAnnotations(...)` on a `@tool`, or for "
            "a tool served from an OpenAPI spec in the provider's `mcp_component_fn`. Unset: "
            + ", ".join(f"{name} ({', '.join(unset[name])})" for name in new)
        )
    if stale := sorted(unset_allowed - set(unset)):
        findings.append(
            "Remove these from `unset-hints` in [tool.mcp-architecture], they set every hint "
            f"now or are gone: {stale}"
        )
    if missing := sorted(writes - listed):
        findings.append(
            "These tools can change something upstream (readOnlyHint is not true). Add them to "
            "`write-tools` in [tool.mcp-architecture] of pyproject.toml so a reviewer reads them, "
            f"or set readOnlyHint=True if they only read: {missing}"
        )
    if extra := sorted(listed - writes):
        findings.append(
            "These are in `write-tools` in [tool.mcp-architecture] but are not write tools, "
            f"remove them, or set readOnlyHint=False if they write: {extra}"
        )
    return findings


def _names(config: _Table, key: str) -> set[str]:
    return set(cast(list[str], config.get(key, [])))


def _annotation(tool: Tool, hint: str) -> bool | None:
    if tool.annotations is None:
        return None
    return cast(
        bool | None, tool.annotations.model_dump(by_alias=True, exclude_none=True).get(hint)
    )


def _unset_hints(tool: Tool) -> list[str]:
    return [hint for hint in _HINTS if _annotation(tool, hint) is None]
