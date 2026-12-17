"""What a change to the surface an MCP serves costs in `surface-version`.

A client, and the agent behind it, reads the tools, the instructions, the resources and the
prompts, so a change to them is a change to an API. This module compares two surfaces, as
`surface.py` records them, and says which level of semver the change needs and why.
"""

import json
import re
from enum import IntEnum
from typing import NamedTuple, override

from pydantic import BaseModel, JsonValue

type Json = dict[str, JsonValue]

_VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
_MAX_KEYWORDS = ("maxLength", "maxItems", "maxProperties", "maximum", "exclusiveMaximum")
_MIN_KEYWORDS = ("minLength", "minItems", "minProperties", "minimum", "exclusiveMinimum")
_STRUCTURAL_KEYWORDS = {
    "properties",
    "required",
    "items",
    "additionalProperties",
    "anyOf",
    "oneOf",
    "allOf",
    "$defs",
    "type",
    "enum",
    "const",
    *_MAX_KEYWORDS,
    *_MIN_KEYWORDS,
}
_COLLECTIONS = (
    ("tools", "name", "tool"),
    ("resources", "uri", "resource"),
    ("resourceTemplates", "uriTemplate", "resource template"),
    ("prompts", "name", "prompt"),
)


class Level(IntEnum):
    MINOR = 1
    MAJOR = 2


class Change(BaseModel, frozen=True):
    level: Level
    reason: str


class Version(NamedTuple):
    major: int
    minor: int
    patch: int

    @override
    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


def parse_version(text: object) -> Version | None:
    """The version `text` names, or None when it is not `MAJOR.MINOR.PATCH` of plain numbers."""
    if not isinstance(text, str) or not (match := _VERSION.fullmatch(text)):
        return None
    return Version(*(int(part) for part in match.groups()))


def classify(recorded: Json, served: Json) -> list[Change]:
    """Each change from the `recorded` surface to the `served` one, with the level it needs.

    Major: a tool, resource, resource template or prompt removed or renamed, a parameter or
    argument removed or renamed, a new required parameter or argument, an optional one made
    required, a narrowed type, enum or bound, an output field removed, an output dropped.
    Minor: every other difference, such as a description, the instructions, an annotation, a
    served skill's content, a widened type, or something new that is optional.
    """
    changes: list[Change] = []
    if recorded.get("instructions") != served.get("instructions"):
        changes.append(_minor("the server instructions changed"))
    for collection, key, noun in _COLLECTIONS:
        changes.extend(_collection_changes(recorded, served, collection, key, noun))
    return changes


def needed_version(recorded: Version, changes: list[Change]) -> Version:
    """The lowest version that carries `changes` on top of `recorded`."""
    if any(change.level is Level.MAJOR for change in changes):
        return Version(recorded.major + 1, 0, 0)
    if changes:
        return Version(recorded.major, recorded.minor + 1, 0)
    return recorded


def describe(changes: list[Change]) -> str:
    """The changes as one line each, the ones that need a major version first."""
    ordered = sorted(changes, key=lambda change: -change.level)
    return "\n".join(f"- {change.level.name.lower()}: {change.reason}" for change in ordered)


def _major(reason: str) -> Change:
    return Change(level=Level.MAJOR, reason=reason)


def _minor(reason: str) -> Change:
    return Change(level=Level.MINOR, reason=reason)


def _obj(value: JsonValue | None) -> Json:
    return value if isinstance(value, dict) else {}


def _entries(surface: Json, collection: str, key: str) -> dict[str, Json]:
    items = surface.get(collection)
    entries = [_obj(item) for item in items] if isinstance(items, list) else []
    return {str(entry.get(key)): entry for entry in entries}


def _collection_changes(
    recorded: Json, served: Json, collection: str, key: str, noun: str
) -> list[Change]:
    before = _entries(recorded, collection, key)
    after = _entries(served, collection, key)
    changes = [
        _major(f"{noun} `{name}` removed or renamed") for name in before if name not in after
    ]
    changes += [_minor(f"{noun} `{name}` added") for name in after if name not in before]
    for name in before.keys() & after.keys():
        changes.extend(_entry_changes(f"{noun} `{name}`", before[name], after[name]))
    return changes


def _entry_changes(subject: str, old: Json, new: Json) -> list[Change]:
    changes: list[Change] = []
    for field in sorted(old.keys() | new.keys()):
        if old.get(field) == new.get(field):
            continue
        match field:
            case "inputSchema":
                changes.extend(
                    _schema_changes(
                        _obj(old.get(field)),
                        _obj(new.get(field)),
                        subject=subject,
                        path="",
                        is_input=True,
                    )
                )
            case "outputSchema":
                changes.extend(_output_changes(subject, old.get(field), new.get(field)))
            case "arguments":
                changes.extend(_argument_changes(subject, old.get(field), new.get(field)))
            case _:
                changes.append(_minor(f"{subject}: {field} changed"))
    return changes


def _output_changes(subject: str, old: JsonValue | None, new: JsonValue | None) -> list[Change]:
    if new is None:
        return [_major(f"{subject}: output removed")]
    if old is None:
        return [_minor(f"{subject}: output added")]
    return _schema_changes(_obj(old), _obj(new), subject=subject, path="", is_input=False)


def _argument_changes(subject: str, old: JsonValue | None, new: JsonValue | None) -> list[Change]:
    before = _named(old)
    after = _named(new)
    changes = [
        _major(f"{subject}: argument `{name}` removed or renamed")
        for name in before
        if name not in after
    ]
    for name, argument in after.items():
        if name not in before:
            required = argument.get("required") is True
            changes.append(
                _major(f"{subject}: new required argument `{name}`")
                if required
                else _minor(f"{subject}: new optional argument `{name}`")
            )
        elif before[name] != argument:
            was_required = before[name].get("required") is True
            if argument.get("required") is True and not was_required:
                changes.append(_major(f"{subject}: argument `{name}` became required"))
            else:
                changes.append(_minor(f"{subject}: argument `{name}` changed"))
    return changes


def _named(value: JsonValue | None) -> dict[str, Json]:
    items = value if isinstance(value, list) else []
    return {str(_obj(item).get("name")): _obj(item) for item in items}


def _schema_changes(
    old: Json, new: Json, *, subject: str, path: str, is_input: bool
) -> list[Change]:
    """Each change from the schema `old` to `new`, found at `path` in a tool's input or output.

    A bound, a type or an enum narrowing is only a break in an input, which a client fills; in an
    output it is a different shape the client may not expect, so it stays minor.
    """
    where = _location(subject, path, is_input=is_input)
    changes: list[Change] = []
    if is_input:
        changes.extend(_narrowing(old, new, where))
    elif _types(old) != _types(new) and _types(old) and _types(new):
        changes.append(_minor(f"{where}: type changed"))
    changes.extend(_property_changes(old, new, subject=subject, path=path, is_input=is_input))
    changes.extend(_nested_changes(old, new, subject=subject, path=path, is_input=is_input))
    for keyword in sorted(old.keys() | new.keys()):
        if keyword not in _STRUCTURAL_KEYWORDS and old.get(keyword) != new.get(keyword):
            changes.append(_minor(f"{where}: {keyword} changed"))
    return changes


def _location(subject: str, path: str, *, is_input: bool) -> str:
    if not path:
        return f"{subject}: {'input' if is_input else 'output'} schema"
    return f"{subject}: {'parameter' if is_input else 'output field'} `{path}`"


def _property_changes(
    old: Json, new: Json, *, subject: str, path: str, is_input: bool
) -> list[Change]:
    before = _obj(old.get("properties"))
    after = _obj(new.get("properties"))
    required_before = _names(old.get("required"))
    required_after = _names(new.get("required"))
    changes: list[Change] = []
    for name in before:
        if name not in after:
            changes.append(
                _major(
                    _location(subject, _join(path, name), is_input=is_input) + " removed or renamed"
                )
            )
    for name in after:
        child = _join(path, name)
        where = _location(subject, child, is_input=is_input)
        if name not in before:
            if is_input and name in required_after:
                changes.append(_major(f"{where} is new and required"))
            else:
                changes.append(_minor(f"{where} added"))
            continue
        if is_input and name in required_after and name not in required_before:
            changes.append(_major(f"{where} became required"))
        elif name in required_before and name not in required_after:
            changes.append(_minor(f"{where} is no longer required"))
        changes.extend(
            _schema_changes(
                _obj(before[name]),
                _obj(after[name]),
                subject=subject,
                path=child,
                is_input=is_input,
            )
        )
    return changes


def _nested_changes(
    old: Json, new: Json, *, subject: str, path: str, is_input: bool
) -> list[Change]:
    changes: list[Change] = []
    for keyword in ("items", "additionalProperties"):
        if isinstance(old.get(keyword), dict) and isinstance(new.get(keyword), dict):
            changes.extend(
                _schema_changes(
                    _obj(old[keyword]),
                    _obj(new[keyword]),
                    subject=subject,
                    path=f"{path}[]",
                    is_input=is_input,
                )
            )
        elif old.get(keyword) != new.get(keyword):
            changes.append(
                _minor(f"{_location(subject, path, is_input=is_input)}: {keyword} changed")
            )
    for keyword in ("anyOf", "oneOf", "allOf"):
        before = old.get(keyword)
        after = new.get(keyword)
        if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
            for old_member, new_member in zip(before, after, strict=True):
                changes.extend(
                    _schema_changes(
                        _obj(old_member),
                        _obj(new_member),
                        subject=subject,
                        path=path,
                        is_input=is_input,
                    )
                )
        elif before != after:
            changes.append(
                _minor(f"{_location(subject, path, is_input=is_input)}: {keyword} changed")
            )
    definitions_before = _obj(old.get("$defs"))
    definitions_after = _obj(new.get("$defs"))
    for name in definitions_before.keys() | definitions_after.keys():
        if name not in definitions_after or name not in definitions_before:
            verb = "removed" if name not in definitions_after else "added"
            changes.append(_minor(f"{subject}: model `{name}` {verb}"))
        else:
            changes.extend(
                _schema_changes(
                    _obj(definitions_before[name]),
                    _obj(definitions_after[name]),
                    subject=subject,
                    path=name,
                    is_input=is_input,
                )
            )
    return changes


def _narrowing(old: Json, new: Json, where: str) -> list[Change]:
    changes: list[Change] = []
    old_types = _types(old)
    new_types = _types(new)
    widened_numbers = "number" in new_types
    lost = {kind for kind in old_types - new_types if not (widened_numbers and kind == "integer")}
    if old_types and new_types and lost:
        changes.append(_major(f"{where}: type narrowed, no longer {', '.join(sorted(lost))}"))
    elif old_types != new_types and old_types and new_types:
        changes.append(_minor(f"{where}: type widened"))
    old_values = _enum(old)
    new_values = _enum(new)
    if new_values is not None and (old_values is None or old_values - new_values):
        removed = sorted(old_values - new_values) if old_values is not None else []
        detail = f"values {', '.join(removed)} removed" if removed else "now limited to an enum"
        changes.append(_major(f"{where}: enum narrowed, {detail}"))
    elif old_values != new_values:
        changes.append(_minor(f"{where}: enum widened"))
    for keywords, tighter in ((_MAX_KEYWORDS, _lower), (_MIN_KEYWORDS, _higher)):
        for keyword in keywords:
            before = _number(old.get(keyword))
            after = _number(new.get(keyword))
            if after is not None and (before is None or tighter(after, before)):
                changes.append(_major(f"{where}: {keyword} tightened"))
            elif before != after:
                changes.append(_minor(f"{where}: {keyword} relaxed"))
    return changes


def _lower(after: float, before: float) -> bool:
    return after < before


def _higher(after: float, before: float) -> bool:
    return after > before


def _number(value: JsonValue | None) -> float | None:
    return value if isinstance(value, int | float) and not isinstance(value, bool) else None


def _names(value: JsonValue | None) -> set[str]:
    return {str(name) for name in value} if isinstance(value, list) else set()


def _enum(schema: Json) -> set[str] | None:
    """The values the schema allows, as JSON text, or None when it allows any."""
    values = schema.get("enum")
    if isinstance(values, list):
        return {_text(value) for value in values}
    if "const" in schema:
        return {_text(schema["const"])}
    return None


def _text(value: JsonValue) -> str:
    return json.dumps(value, sort_keys=True)


def _types(schema: Json) -> set[str]:
    """The JSON types a schema allows, a `$ref` counting as its own name."""
    kinds: set[str] = set()
    declared = schema.get("type")
    if isinstance(declared, str):
        kinds.add(declared)
    elif isinstance(declared, list):
        kinds.update(str(kind) for kind in declared)
    if isinstance(reference := schema.get("$ref"), str):
        kinds.add(reference)
    members = schema.get("anyOf")
    for member in members if isinstance(members, list) else []:
        kinds |= _types(_obj(member))
    return kinds


def _join(path: str, name: str) -> str:
    return f"{path}.{name}" if path else name
