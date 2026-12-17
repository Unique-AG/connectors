from collections.abc import Mapping
from typing import cast, Literal

from pydantic import BaseModel
from pydantic import ValidationError
import unique_sdk

from space_config_mcp.shared import ConductConfig
from space_config_mcp.shared import SpaceConfigError
from space_config_mcp.shared import TranslationConfig
from space_config_mcp.upstream import Upstream


async def plan_module_writes(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    space_id: str,
    config: Mapping[str, object],
    match: Literal["id", "name"],
) -> ModulesPlan:
    """The module configurations to write for a configuration, and the modules left out.

    A revert finds a module by its id, since the snapshot is of this space. An import finds it by
    name, so it works across spaces. A configuration that fails validation, or a malformed entry,
    stops the call here, before anything is written. A module this space does not have, or has
    twice under one name, is left out with the reason.
    """
    entries = _entries(config)
    if not entries:
        return ModulesPlan(writes=[], skipped=[])
    live = await upstream.list_modules(user_id, company_id, space_id)
    live_ids = {module.id for module in live}
    ids_by_name: dict[str, list[str]] = {}
    for module in live:
        ids_by_name.setdefault(module.name, []).append(module.id)

    writes: list[ModuleWrite] = []
    skipped: list[str] = []
    planned: set[str] = set()
    for entry in entries:
        found = _find(entry, match=match, live_ids=live_ids, ids_by_name=ids_by_name)
        if found.module_id is None:
            skipped.append(f"{entry.label}: {found.reason}")
        elif found.module_id in planned:
            skipped.append(f"{entry.label}: listed twice, the first one is used")
        else:
            planned.add(found.module_id)
            writes.append(
                ModuleWrite(
                    module_id=found.module_id,
                    label=entry.label,
                    configuration=entry.configuration,
                )
            )
    return ModulesPlan(writes=writes, skipped=skipped)


async def write_modules(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    plan: ModulesPlan,
    before: str,
) -> list[str]:
    """Write the planned configurations, after the space's own fields, and name those written.

    A write can still fail halfway. The error then says what was written and what was not, since
    the client sees no other message, and where the state before is.
    """
    written: list[str] = []
    for write in plan.writes:
        try:
            await upstream.modify_module(
                user_id, company_id, write.module_id, configuration=write.configuration
            )
        except unique_sdk.UniqueError as error:
            not_written = ", ".join(item.label for item in plan.writes[len(written) :])
            done = ", ".join(["the space's own fields", *written])
            raise SpaceConfigError(
                f"Writing the configuration of {write.label} failed: {error}. "
                f"Written before it: {done}. Not written: {not_written}. {before}"
            ) from error
        written.append(write.label)
    return written


def _entries(config: Mapping[str, object]) -> list[_Entry]:
    raw = config.get("modules")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise SpaceConfigError("modules must be a list.")
    entries: list[_Entry] = []
    for index, item in enumerate(cast(list[object], raw)):
        if not isinstance(item, dict):
            raise SpaceConfigError(f"modules[{index}] must be an object.")
        row = cast(dict[str, object], item)
        configuration = row.get("configuration")
        if configuration is None:
            continue
        if not isinstance(configuration, dict):
            raise SpaceConfigError(f"modules[{index}].configuration must be an object.")
        name, module_id = row.get("name"), row.get("id")
        entry = _Entry(
            label=_label(name, module_id, index),
            name=name if isinstance(name, str) and name else None,
            module_id=module_id if isinstance(module_id, str) and module_id else None,
            configuration=cast(dict[str, object], configuration),
        )
        if entry.name is not None:
            _validate(entry.name, entry.configuration)
        entries.append(entry)
    return entries


def _label(name: object, module_id: object, index: int) -> str:
    if isinstance(name, str) and name:
        return name
    return module_id if isinstance(module_id, str) and module_id else f"modules[{index}]"


def _find(
    entry: _Entry,
    *,
    match: Literal["id", "name"],
    live_ids: set[str],
    ids_by_name: dict[str, list[str]],
) -> _Target:
    if match == "id":
        if entry.module_id is None:
            return _Target(reason="it has no id to find it by")
        if entry.module_id not in live_ids:
            return _Target(reason="it is not in this space any more")
        return _Target(module_id=entry.module_id)
    if entry.name is None:
        return _Target(reason="it has no name to find it by")
    candidates = ids_by_name.get(entry.name, [])
    if not candidates:
        return _Target(reason="this space has no module of that name")
    if len(candidates) > 1:
        return _Target(
            reason=f"this space has {len(candidates)} modules of that name, so none is written"
        )
    return _Target(module_id=candidates[0])


def _validate(module_name: str, raw_config: dict[str, object]) -> None:
    try:
        if module_name == "SwappableIntelligence":
            ConductConfig.model_validate(raw_config)
        elif module_name == "TranslatorV2":
            nested = cast(dict[str, object], raw_config.get("TranslationConfig") or {})
            TranslationConfig.model_validate(nested)
    except ValidationError as exc:
        raise SpaceConfigError(
            f"Module {module_name!r} configuration failed validation: {exc}"
        ) from exc


class ModuleWrite(BaseModel):
    """One module configuration to write."""

    module_id: str
    label: str
    configuration: dict[str, object]


class ModulesPlan(BaseModel):
    """The configurations to write, and the modules left out with the reason."""

    writes: list[ModuleWrite]
    skipped: list[str]


class _Target(BaseModel):
    module_id: str | None = None
    reason: str = ""


class _Entry(BaseModel):
    label: str
    name: str | None
    module_id: str | None
    configuration: dict[str, object]
