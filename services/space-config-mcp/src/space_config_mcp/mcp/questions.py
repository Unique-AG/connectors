from collections.abc import Mapping, Sequence
from typing import cast

from space_config_mcp import contexts
from space_config_mcp.shared import AccessEntry
from space_config_mcp.shared import AccessEntryParam

_LISTED = 15
_EXCERPT = 300


def side_panel_question(switch: contexts.SidePanelSwitch) -> str:
    now = (
        f"It shows {switch.current_file_name!r} now."
        if switch.current_file_name is not None
        else "It shows no file now."
    )
    return (
        f"Show {switch.new_file_name!r} in the side panel of this space? "
        f"Every user of the space sees it in every chat. {now}"
    )


def access_grant_question(entries: Sequence[AccessEntryParam]) -> str:
    people = [f"- {entry.entity_type.lower()} {entry.entity_id}: {entry.type}" for entry in entries]
    return f"Give these users or groups access to this space?\n{_bullets(people)}"


def access_removal_question(*, entries: Sequence[AccessEntry], unknown_ids: Sequence[str]) -> str:
    people = [f"- {entry.entity_type.lower()} {entry.entity_id}: {entry.type}" for entry in entries]
    people += [
        f"- the entry {entry_id}, which is not in the current list" for entry_id in unknown_ids
    ]
    return (
        "Remove this access from the space? It ends at once, and reverting a snapshot cannot "
        f"restore it.\n{_bullets(people)}"
    )


def snapshots_deletion_question(*, count: int) -> str:
    stored = (
        f"all {count} stored versions of its configuration"
        if count
        else "its stored configuration (there are none now)"
    )
    return (
        f"Permanently delete {stored}? Snapshots are the way back from a change, and this cannot "
        f"be undone."
    )


def import_question(config: Mapping[str, object]) -> str:
    named = _module_names(config.get("modules"))
    touched = f" It also sets the configuration of: {', '.join(named)}." if named else ""
    servers = mcp_server_labels(config)
    attached = (
        f" It attaches or switches these MCP servers: {', '.join(servers)}." if servers else ""
    )
    left_out = (
        " Its access list and scope rules are not imported."
        if "assistantAccess" in config or "scopeRules" in config
        else ""
    )
    return (
        "Replace this space's configuration with the imported one? "
        f"It sets: {', '.join(contexts.applied_fields(config)) or 'nothing'}."
        f"{touched}{attached}{left_out} A snapshot is taken first."
    )


def revert_question(
    *, snapshot_id: str, label: str | None, captured_at: str | None, mcp_servers: Sequence[str]
) -> str:
    named = f"{label!r}, taken {captured_at}" if label and captured_at else snapshot_id
    servers = (
        f" It sets these MCP servers as the snapshot had them: {', '.join(mcp_servers)}. "
        "A server attached since stays attached."
        if mcp_servers
        else ""
    )
    return (
        f"Restore this space to the snapshot {named}? Its configuration goes back to that "
        f"state and changes made since are replaced.{servers} The access list is not restored. "
        f"A snapshot is taken first."
    )


def mcp_server_labels(config: Mapping[str, object]) -> list[str]:
    """The MCP servers a configuration binds, each with whether it is on, as `Name (on)`."""
    bindings = config.get("assistantMcpServers") or config.get("mcpServers")
    if not isinstance(bindings, list):
        return []
    labels: list[str] = []
    for binding in cast(list[object], bindings):
        if isinstance(binding, dict):
            row = cast(dict[str, object], binding)
            name = row.get("name") or row.get("mcpServerId")
            labels.append(f"{name} ({'off' if row.get('isEnabled') is False else 'on'})")
    return labels


def conduct_question(changes: Mapping[str, object]) -> str:
    lines = [f"- {name}: {_shown(value)}" for name, value in changes.items()]
    return (
        "Change how this space's agent is set up? It affects every user of the space.\n"
        f"{_bullets(lines)}"
    )


def space_question(changes: Mapping[str, object]) -> str:
    lines = [f"- {name}: {_shown(value)}" for name, value in changes.items()]
    return f"Change this space? It affects every user of the space.\n{_bullets(lines)}"


def module_question(*, module_name: str | None, module_id: str, keys: Sequence[str]) -> str:
    return (
        f"Change the configuration of the {module_name or 'unknown'} module ({module_id})? "
        f"These keys are written without a schema check: {', '.join(sorted(keys))}. "
        f"It affects every user of the space."
    )


def _module_names(modules: object) -> list[str]:
    if not isinstance(modules, list):
        return []
    named: list[str] = []
    for module in cast(list[object], modules):
        if isinstance(module, dict) and "name" in module:
            named.append(str(cast(dict[str, object], module)["name"]))
    return named


def _bullets(lines: Sequence[str]) -> str:
    shown = list(lines[:_LISTED])
    if len(lines) > _LISTED:
        shown.append(f"- and {len(lines) - _LISTED} more")
    return "\n".join(shown)


def _shown(value: object) -> str:
    if isinstance(value, list | tuple):
        return ", ".join(str(item) for item in cast(Sequence[object], value)) or "none"
    if isinstance(value, dict):
        return ", ".join(sorted(str(key) for key in cast(Mapping[object, object], value))) or "none"
    if not isinstance(value, str):
        return str(value)
    text = " ".join(value.split())
    return f'"{text[:_EXCERPT].rstrip()}…"' if len(text) > _EXCERPT else f'"{text}"'
