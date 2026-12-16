from collections.abc import Mapping
from typing import cast

from pydantic import BaseModel

from space_config_mcp.shared import SpaceConfigError
from space_config_mcp.upstream import Upstream


async def plan_mcp_bindings(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    space_id: str,
    config: Mapping[str, object],
) -> McpBindingsPlan:
    """The `mcpServers` to write for the MCP server bindings a configuration holds.

    `get_space` names them `assistantMcpServers`, so an export and a snapshot do too; the write
    takes `mcpServers`, and a hand-written config may use that name. The API refuses a whole
    update when one binding names a server that is gone, a server restricted to other spaces, or
    a tool the server no longer has, so each is checked against the company's servers first and
    left out with a reason. Only the servers it lists change: one attached since is left as it is.
    """
    bindings = _bindings(config)
    if not bindings:
        return McpBindingsPlan(servers=[], skipped=[])
    catalogue = (await upstream.list_mcp_servers(user_id, company_id))["mcpServers"]
    available = {server["id"]: server for server in catalogue}

    servers: list[dict[str, object]] = []
    skipped: list[str] = []
    planned: set[str] = set()
    for binding in bindings:
        server = available.get(binding.server_id)
        if server is None:
            skipped.append(f"{binding.label}: the server is not available to this company any more")
        elif server["isSpaceRestricted"] and space_id not in server["allowedSpaceIds"]:
            skipped.append(f"{binding.label}: the server is not allowed for this space")
        elif binding.server_id in planned:
            skipped.append(f"{binding.label}: listed twice, the first one is used")
        else:
            planned.add(binding.server_id)
            offered = {tool["name"] for tool in server["tools"]}
            entry = _entry(binding, offered=offered)
            if isinstance(entry, str):
                skipped.append(f"{binding.label}: {entry}")
            else:
                servers.append(entry)
                skipped.extend(_left_out_tools(binding, offered=offered))
    return McpBindingsPlan(servers=servers, skipped=skipped)


def _entry(binding: _Binding, *, offered: set[str]) -> dict[str, object] | str:
    """The `mcpServers` entry for a binding, or why it cannot be written."""
    if not binding.enabled:
        return {"mcpServerId": binding.server_id, "tools": []}
    if binding.enabled_tools is None:
        return {"mcpServerId": binding.server_id}
    if not binding.enabled_tools:
        # No tool of an enabled server is on, which the API reads as the server being off.
        return {"mcpServerId": binding.server_id, "tools": []}
    kept = [name for name in binding.enabled_tools if name in offered]
    if not kept:
        return "none of the tools it had on exist any more"
    return {
        "mcpServerId": binding.server_id,
        "tools": [{"name": name, "isEnabled": True} for name in kept],
    }


def _left_out_tools(binding: _Binding, *, offered: set[str]) -> list[str]:
    gone = [name for name in binding.enabled_tools or [] if name not in offered]
    return [f"{binding.label}: the tool {name} does not exist any more, left out" for name in gone]


def _bindings(config: Mapping[str, object]) -> list[_Binding]:
    field = "assistantMcpServers" if config.get("assistantMcpServers") is not None else "mcpServers"
    raw = config.get(field)
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise SpaceConfigError(f"{field} must be a list of MCP server bindings.")
    return [
        _binding(item, where=f"{field}[{index}]")
        for index, item in enumerate(cast(list[object], raw))
    ]


def _binding(item: object, *, where: str) -> _Binding:
    if not isinstance(item, dict):
        raise SpaceConfigError(f"{where} must be an object.")
    row = cast(dict[str, object], item)
    server_id = row.get("mcpServerId")
    if not isinstance(server_id, str) or not server_id:
        raise SpaceConfigError(f"{where} needs an mcpServerId.")
    enabled = row.get("isEnabled", True)
    # Never coerce: a string "false" is truthy and would switch a server on.
    if not isinstance(enabled, bool):
        raise SpaceConfigError(f"{where}.isEnabled must be true or false, not {enabled!r}.")
    name = row.get("name")
    return _Binding(
        server_id=server_id,
        label=name if isinstance(name, str) and name else server_id,
        enabled=enabled,
        enabled_tools=_enabled_tools(row.get("tools"), where=f"{where}.tools"),
    )


def _enabled_tools(tools: object, *, where: str) -> list[str] | None:
    """The names of the tools that are on, or None when the binding makes no choice."""
    if tools is None:
        return None
    if not isinstance(tools, list):
        raise SpaceConfigError(f"{where} must be a list.")
    names: list[str] = []
    for index, item in enumerate(cast(list[object], tools)):
        tool = cast(dict[str, object], item) if isinstance(item, dict) else {}
        name, is_on = tool.get("name"), tool.get("isEnabled")
        if not isinstance(name, str) or not name or not isinstance(is_on, bool):
            raise SpaceConfigError(f"{where}[{index}] needs a name and isEnabled true or false.")
        if is_on and name not in names:
            names.append(name)
    # An empty list carries no choice: the server is on and every tool it offers is on.
    return names if tools else None


class McpBindingsPlan(BaseModel):
    """The `mcpServers` body to send, and the bindings it leaves out with the reason."""

    servers: list[dict[str, object]]
    skipped: list[str]


class _Binding(BaseModel):
    server_id: str
    label: str
    enabled: bool
    enabled_tools: list[str] | None
