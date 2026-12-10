"""The environment variables an MCP reads, which are a contract with whoever deploys it."""

import json
import re
import tempfile
import types
from enum import Enum
from pathlib import Path
from typing import Annotated, Literal, cast, get_args, get_origin

from pydantic import AliasChoices, AliasPath, Secret, SecretBytes, SecretStr
from pydantic.fields import FieldInfo
from pydantic_core import to_jsonable_python
from pydantic_settings import BaseSettings

from mcp_architecture.settings import package_settings

SNAPSHOT = Path("tests") / "settings_surface.generated.json"
TEMP_DIR = "<temp dir>"
COMPUTED_DEFAULT = "<computed from other fields>"
SECRET_PLACEHOLDER = "<secret>"
SECRET_NAME = re.compile(r"secret|password|passwd|token|api_?key|private_?key|credential", re.I)
SECRET_TYPES = (SecretStr, SecretBytes, Secret)
DEPLOY_STEPS = (
    "A breaking change reaches whoever deploys this MCP. Update the chart values "
    "(`deploy/helm-charts`), `.env.example` and the deploy guide "
    "(`packages/mcp-architecture/guides/deploy.md`) before you merge."
)

type Entry = dict[str, object]
type Surface = dict[str, dict[str, Entry]]


def settings_surface_findings(root: Path, package: str, *, update: bool) -> list[str]:
    """Compare the MCP at `root` with its recorded settings surface, or record it when `update`."""
    current = settings_surface(package)
    snapshot = root / SNAPSHOT
    if update:
        snapshot.write_text(current)
        return []
    if not snapshot.is_file():
        return [f"{SNAPSHOT} is missing. Run `uv run poe surface`."]
    recorded = snapshot.read_text()
    if recorded == current:
        return []
    return [settings_surface_message(str(SNAPSHOT), settings_surface_changes(recorded, current))]


def settings_surface(package: str) -> str:
    """Every settings class `package` reads: each field's environment variables, type, whether it
    is required and its default, as JSON. A secret is recorded as present, never by value."""
    surface: Surface = {
        f"{settings.__module__}.{settings.__qualname__}": {
            name: _entry(settings, name, field) for name, field in settings.model_fields.items()
        }
        for settings in package_settings(package)
    }
    return json.dumps(surface, indent=2, sort_keys=True) + "\n"


def settings_surface_changes(recorded: str, current: str) -> list[str]:
    """What changed from `recorded` to `current`, one line each, a breaking change first and
    marked `breaking:`. Empty when only a class moved or the file was reformatted."""
    before, after = _by_variable(recorded), _by_variable(current)
    breaking: list[str] = []
    other: list[str] = []
    for variable in sorted(before.keys() - after.keys()):
        breaking.append(
            f"breaking: {variable} ({before[variable][0]}) is gone, removed or renamed: "
            "a deployment that sets it stops working"
        )
    for variable in sorted(after.keys() - before.keys()):
        owner, entry = after[variable]
        if entry["required"]:
            breaking.append(
                f"breaking: {variable} ({owner}) is a new required variable: a deployment that "
                "does not set it fails to start"
            )
        else:
            other.append(f"{variable} ({owner}) is a new optional variable")
    for variable in sorted(before.keys() & after.keys()):
        owner, new = after[variable]
        old = before[variable][1]
        if old["type"] != new["type"]:
            breaking.append(
                f"breaking: {variable} ({owner}) changed type from {old['type']} to {new['type']}"
            )
        if not old["required"] and new["required"]:
            breaking.append(f"breaking: {variable} ({owner}) became required")
        elif old["required"] and not new["required"]:
            other.append(f"{variable} ({owner}) is optional now")
        if old["default"] != new["default"] and not old["required"] and not new["required"]:
            other.append(
                f"{variable} ({owner}) default changed from {json.dumps(old['default'])} to "
                f"{json.dumps(new['default'])}"
            )
    return [*breaking, *other]


def settings_surface_message(snapshot: str, changes: list[str]) -> str:
    """The finding for `changes`, which says whether a deployer must act."""
    lines = "\n".join(f"- {change}" for change in changes) or "- no variable changed"
    if any(change.startswith("breaking:") for change in changes):
        return (
            f"The environment variables of the settings no longer match {snapshot}, with a "
            f"BREAKING change:\n{lines}\n{DEPLOY_STEPS} Then run `uv run poe surface` and "
            "commit it."
        )
    return (
        f"The environment variables of the settings no longer match {snapshot}, without a "
        f"breaking change:\n{lines}\nIf you meant it, run `uv run poe surface` and commit it."
    )


def _by_variable(surface: str) -> dict[str, tuple[str, Entry]]:
    classes = cast(Surface, json.loads(surface))
    return {
        variable: (settings, entry)
        for settings, fields in classes.items()
        for entry in fields.values()
        for variable in cast(list[str], entry["variables"])
    }


def _entry(settings: type[BaseSettings], name: str, field: FieldInfo) -> Entry:
    return {
        "variables": _variables(settings, name, field),
        "type": _type_name(field.annotation),
        "required": field.is_required(),
        "default": _default(name, field),
    }


def _variables(settings: type[BaseSettings], name: str, field: FieldInfo) -> list[str]:
    config = settings.model_config
    aliases = _aliases(field.validation_alias or field.alias)
    reads_name = not aliases or bool(
        config.get("validate_by_name") or config.get("populate_by_name")
    )
    names = [*aliases, f"{config.get('env_prefix', '')}{name}"] if reads_name else aliases
    if not config.get("case_sensitive", False):
        names = [variable.upper() for variable in names]
    return list(dict.fromkeys(names))


def _aliases(alias: str | AliasPath | AliasChoices | None) -> list[str]:
    if alias is None:
        return []
    if isinstance(alias, str):
        return [alias]
    if isinstance(alias, AliasPath):
        return [str(alias.path[0])]
    return [name for choice in alias.choices for name in _aliases(choice)]


def _default(name: str, field: FieldInfo) -> object:
    if field.is_required():
        return None
    if field.default_factory_takes_validated_data:
        return COMPUTED_DEFAULT
    value = cast(object, field.get_default(call_default_factory=True))
    if _holds_secret(field.annotation) and value not in (None, "", [], {}):
        return SECRET_PLACEHOLDER
    if isinstance(value, str) and value and SECRET_NAME.search(name):
        return SECRET_PLACEHOLDER
    if isinstance(value, set | frozenset):
        value = sorted(cast(set[object], value), key=repr)
    recorded = cast(object, to_jsonable_python(value, fallback=repr))
    if isinstance(recorded, str) and recorded.startswith(tempfile.gettempdir()):
        return recorded.replace(tempfile.gettempdir(), TEMP_DIR, 1)
    return recorded


def _args(annotation: object) -> tuple[object, ...]:
    return cast(tuple[object, ...], get_args(annotation))


def _holds_secret(annotation: object) -> bool:
    args = _args(annotation)
    if isinstance(annotation, type) and issubclass(annotation, SECRET_TYPES):
        return True
    return any(_holds_secret(arg) for arg in args)


def _type_name(annotation: object) -> str:
    origin = cast(object, get_origin(annotation))
    args = _args(annotation)
    if origin is Annotated:
        return _type_name(args[0])
    if origin is types.UnionType:
        return " | ".join(_type_name(arg) for arg in args)
    if origin is Literal:
        values = ", ".join(repr(_literal_value(arg)) for arg in args)
        return f"Literal[{values}]"
    if origin is not None:
        name = _name(origin)
        return f"{name}[{', '.join(_type_name(arg) for arg in args)}]" if args else name
    if annotation is None or annotation is type(None):
        return "None"
    return _name(annotation)


def _name(thing: object) -> str:
    return thing.__name__ if isinstance(thing, type) else str(thing)


def _literal_value(arg: object) -> object:
    return cast(object, arg.value) if isinstance(arg, Enum) else arg
