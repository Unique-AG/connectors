from collections.abc import Iterator, Mapping
import json
from typing import cast, Literal

from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter

from space_config_mcp.persistence import Persistence
from space_config_mcp.upstream import Upstream

_MAX_CHANGES = 100
_PREVIEW_CHARS = 300
_CONFIG = TypeAdapter(dict[str, object])

# The API changes these without anyone editing the space, and a row's ID changes when the API
# recreates the row. Free-form fields are compared whole, since a key called `id` there may
# mean something.
_IGNORED_KEYS = frozenset(
    {"createdAt", "updatedAt", "id", "moduleId", "companyId", "createdBy", "updatedBy"}
)
_FREE_FORM_FIELDS = frozenset({"settings", "configuration", "toolDefinition", "subAgentSettings"})
# What names a row, so a reordered list is not a difference and a recreated row is not a new one.
_ROW_IDENTITY: Mapping[str, tuple[str, ...]] = {
    "modules": ("name",),
    "assistantPrompts": ("title",),
    "assistantMcpServers": ("mcpServerId",),
    "assistantAccess": ("entityType", "entityId"),
    "scopeRules": ("title",),
    "switchableLanguageModels": ("displayName",),
    "tools": ("name",),
}
# The top-level fields `revert_space` writes back, and so the ones whose difference it undoes.
# A test keeps this in step with `revert_space`.
_REVERTED_FIELDS = frozenset(
    {
        "name",
        "explanation",
        "alert",
        "languageModel",
        "allowModelSwitching",
        "isPinned",
        "settings",
        "switchableLanguageModels",
        "chatUpload",
        "assistantPrompts",
    }
)


async def diff_snapshot(
    *,
    upstream: Upstream,
    persistence: Persistence,
    user_id: str,
    company_id: str,
    space_id: str,
    snapshot_id: str,
) -> SnapshotDiff:
    """Compare a stored snapshot with the space as it is now. Changes nothing."""
    snapshot = await persistence.get_snapshot(
        user_id, company_id, space_id=space_id, snapshot_id=snapshot_id
    )
    space = await upstream.get_space(user_id, company_id, space_id)
    # The snapshot went through JSON with `default=str`, so send the live space the same way.
    current = _CONFIG.validate_json(json.dumps(dict(space), default=str))
    changes = list(_compare_mappings(path="", fields=(), snapshot=snapshot, current=current))
    return SnapshotDiff(
        snapshot_id=snapshot_id,
        identical=not changes,
        total_changes=len(changes),
        truncated=len(changes) > _MAX_CHANGES,
        changes=changes[:_MAX_CHANGES],
    )


def _compare(
    *, path: str, fields: tuple[str, ...], snapshot: object, current: object
) -> Iterator[ConfigChange]:
    snapshot_mapping, current_mapping = _as_mapping(snapshot), _as_mapping(current)
    if snapshot_mapping is not None and current_mapping is not None:
        yield from _compare_mappings(
            path=path, fields=fields, snapshot=snapshot_mapping, current=current_mapping
        )
        return
    snapshot_rows, current_rows = _as_rows(snapshot), _as_rows(current)
    if snapshot_rows is not None and current_rows is not None:
        yield from _compare_rows(
            path=path, fields=fields, snapshot=snapshot_rows, current=current_rows
        )
        return
    if snapshot != current:
        yield _change(path, fields, "changed", snapshot=snapshot, current=current)


def _compare_mappings(
    *,
    path: str,
    fields: tuple[str, ...],
    snapshot: Mapping[str, object],
    current: Mapping[str, object],
) -> Iterator[ConfigChange]:
    free_form = not _FREE_FORM_FIELDS.isdisjoint(fields)
    # A null and an absent field mean the same: the API returns null for what was never set.
    before = _comparable(snapshot, free_form=free_form)
    after = _comparable(current, free_form=free_form)
    for key in [*before, *(key for key in after if key not in before)]:
        child_path = f"{path}.{key}" if path else key
        child_fields = (*fields, key)
        if key not in after:
            yield _change(child_path, child_fields, "only_in_snapshot", snapshot=before[key])
        elif key not in before:
            yield _change(child_path, child_fields, "only_in_current", current=after[key])
        else:
            yield from _compare(
                path=child_path, fields=child_fields, snapshot=before[key], current=after[key]
            )


def _compare_rows(
    *,
    path: str,
    fields: tuple[str, ...],
    snapshot: list[Mapping[str, object]],
    current: list[Mapping[str, object]],
) -> Iterator[ConfigChange]:
    free_form = not _FREE_FORM_FIELDS.isdisjoint(fields)
    identity = None if free_form or not fields else _ROW_IDENTITY.get(fields[-1])
    before = _by_identity(snapshot, identity) if identity else None
    after = _by_identity(current, identity) if identity else None
    if before is None or after is None:
        # No name to match on, or two rows share one: a row is the one at its position.
        before = {str(index): row for index, row in enumerate(snapshot)}
        after = {str(index): row for index, row in enumerate(current)}
    for label in [*before, *(label for label in after if label not in before)]:
        row_path = f"{path}[{label}]"
        if label not in after:
            yield _change(row_path, fields, "only_in_snapshot", snapshot=before[label])
        elif label not in before:
            yield _change(row_path, fields, "only_in_current", current=after[label])
        else:
            yield from _compare_mappings(
                path=row_path, fields=fields, snapshot=before[label], current=after[label]
            )


def _comparable(mapping: Mapping[str, object], *, free_form: bool) -> dict[str, object]:
    return {
        key: value
        for key, value in mapping.items()
        if value is not None and (free_form or key not in _IGNORED_KEYS)
    }


def _by_identity(
    rows: list[Mapping[str, object]], identity: tuple[str, ...]
) -> dict[str, Mapping[str, object]] | None:
    """The rows by name, or None when a row has no name or two rows have the same one."""
    named: dict[str, Mapping[str, object]] = {}
    for row in rows:
        parts = [row.get(key) for key in identity]
        if not all(isinstance(part, str) and part for part in parts):
            return None
        label = "/".join(cast(list[str], parts))
        if label in named:
            return None
        named[label] = row
    return named


def _as_mapping(value: object) -> dict[str, object] | None:
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _as_rows(value: object) -> list[Mapping[str, object]] | None:
    if not isinstance(value, list):
        return None
    items = cast(list[object], value)
    rows = [_as_mapping(item) for item in items]
    return None if any(row is None for row in rows) else cast(list[Mapping[str, object]], rows)


def _change(
    path: str,
    fields: tuple[str, ...],
    kind: Literal["changed", "only_in_snapshot", "only_in_current"],
    *,
    snapshot: object = None,
    current: object = None,
) -> ConfigChange:
    return ConfigChange(
        path=path,
        kind=kind,
        snapshot_value=None if kind == "only_in_current" else _preview(snapshot),
        current_value=None if kind == "only_in_snapshot" else _preview(current),
        restored_by_revert=_restored_by_revert(fields, kind),
    )


def _restored_by_revert(
    fields: tuple[str, ...], kind: Literal["changed", "only_in_snapshot", "only_in_current"]
) -> bool:
    """What `revert_space` writes back, apart from the fields in `_REVERTED_FIELDS`.

    A module's `configuration` is put back, but a module is not added or removed. A binding the
    snapshot lists is switched on or off and attached again, but the API leaves a server attached
    since as it is, since only the servers a write lists change.
    """
    if fields[0] == "assistantMcpServers":
        if len(fields) == 1:
            return kind != "only_in_current"
        return fields[1] in {"isEnabled", "tools"}
    return fields[0] in _REVERTED_FIELDS or fields[:2] == ("modules", "configuration")


def _preview(value: object) -> str:
    text = json.dumps(value, sort_keys=True, default=str)
    return text if len(text) <= _PREVIEW_CHARS else f"{text[: _PREVIEW_CHARS - 1]}…"


class ConfigChange(BaseModel):
    """One place where a snapshot and the live space differ."""

    path: str = Field(
        description=(
            "Where the difference is, such as `name`, `settings.sidePanel.contentId` or "
            "`modules[SwappableIntelligence].configuration.maxTurns`. A module, prompt, MCP "
            "server binding or access entry is named by its name, title, server ID or user or "
            "group ID, not by its position."
        )
    )
    kind: Literal["changed", "only_in_snapshot", "only_in_current"] = Field(
        description=(
            "`changed`: both have a value and the values differ. `only_in_snapshot`: the "
            "space has lost it since the snapshot. `only_in_current`: the space has gained it."
        )
    )
    snapshot_value: str | None = Field(
        description=(
            "The value in the snapshot, as JSON text cut to 300 characters, ending in `…` when "
            "cut. Null for `only_in_current`."
        )
    )
    current_value: str | None = Field(
        description=(
            "The value in the space now, as JSON text cut to 300 characters, ending in `…` when "
            "cut. Null for `only_in_snapshot`."
        )
    )
    restored_by_revert: bool = Field(
        description=(
            "Whether `revert_space` with this snapshot would put the snapshot's value back. "
            "False for access, scope rules, an MCP server attached since the snapshot, and a "
            "module that was added or removed: reverting leaves those as they are now."
        )
    )


class SnapshotDiff(BaseModel):
    """What differs between a snapshot and the space as it is now."""

    snapshot_id: str = Field(description="The snapshot compared.")
    identical: bool = Field(
        description=(
            "True when nothing differs. IDs and timestamps are not compared, since the API "
            "changes them without anyone editing the space."
        )
    )
    total_changes: int = Field(description="How many differences there are in all.")
    truncated: bool = Field(
        description="True when there are more differences than `changes` lists."
    )
    changes: list[ConfigChange] = Field(
        description="The differences, at most 100, field by field in the snapshot's order."
    )
