"""The surface of an MCP, everything a client reads, and the snapshot that versions it.

`tests/surface.generated.json` holds the tools, the server instructions, the resources, the
resource templates and the prompts the server lists, and the `surface-version` it was recorded at.
"""

import difflib
import hashlib
import json
from pathlib import Path
from typing import cast

from fastmcp import Client, FastMCP
from fastmcp.client.transports import FastMCPTransport
from mcp_types import TextResourceContents
from pydantic import BaseModel, JsonValue

from mcp_architecture.surface_version import (
    Change,
    Json,
    Level,
    Version,
    classify,
    describe,
    needed_version,
    parse_version,
)
from mcp_architecture.tools import tool_surface

SNAPSHOT = Path("tests") / "surface.generated.json"
VERSION_KEY = "surface-version"
_HASHED_SCHEME = "skill://"


async def served_surface(server: FastMCP, version: str) -> Json:
    """What the server lists, with the `version` it is recorded at. A served skill, which an agent
    follows as instructions, carries the hash of its text, so an edit to its SKILL.md shows."""
    async with Client(server) as client:
        resources = [_listed(resource) for resource in await client.list_resources()]
        for resource in resources:
            if str(resource["uri"]).startswith(_HASHED_SCHEME):
                resource["sha256"] = await _content_hash(client, str(resource["uri"]))
        templates = [_listed(template) for template in await client.list_resource_templates()]
        prompts = [_listed(prompt) for prompt in await client.list_prompts()]
    return {
        VERSION_KEY: version,
        **({"instructions": server.instructions} if server.instructions else {}),
        "tools": cast(list[JsonValue], json.loads(await tool_surface(server))),
        "resources": cast(list[JsonValue], sorted(resources, key=lambda each: str(each["uri"]))),
        "resourceTemplates": cast(
            list[JsonValue], sorted(templates, key=lambda each: str(each["uriTemplate"]))
        ),
        "prompts": cast(list[JsonValue], sorted(prompts, key=lambda each: str(each["name"]))),
    }


def render(surface: Json) -> str:
    return json.dumps(surface, indent=2, sort_keys=True) + "\n"


def declared_version(pyproject: dict[str, dict[str, object]]) -> str | None:
    """`surface-version` from `[tool.mcp-architecture]`, or None when it is not there."""
    table = cast(dict[str, object], pyproject.get("tool", {}).get("mcp-architecture", {}))
    value = table.get(VERSION_KEY)
    return value if isinstance(value, str) else None


def snapshot_findings(snapshot: Path, surface: Json, *, update: bool) -> list[str]:
    """The findings of comparing the served `surface` with the `snapshot`, or of recording it.

    Recording is refused until `surface-version` carries the change, which is what keeps a changed
    description from merging unnoticed.
    """
    recorded = _read(snapshot)
    changes = classify(recorded, surface) if recorded else []
    version = parse_version(surface[VERSION_KEY])
    if version is None:
        return [_invalid_version(surface[VERSION_KEY])]
    refusal = _version_finding(recorded, version, changes) if recorded else None
    if update:
        if refusal:
            return [f"Not recorded. {refusal}"]
        snapshot.write_text(render(surface))
        return []
    if not snapshot.is_file():
        return [f"{SNAPSHOT} is missing. Run `uv run poe surface`."]
    if recorded is not None and render(recorded) == render(surface):
        return []
    return [_mismatch(snapshot, surface, recorded, changes, refusal)]


def _mismatch(
    snapshot: Path, surface: Json, recorded: Json | None, changes: list[Change], refusal: str | None
) -> str:
    kept = snapshot.read_text()
    diff = "".join(
        difflib.unified_diff(
            kept.splitlines(keepends=True),
            render(surface).splitlines(keepends=True),
            fromfile=str(SNAPSHOT),
            tofile="served",
        )
    )
    if recorded is None:
        return f"{SNAPSHOT} is not a surface snapshot. Run `uv run poe surface`.\n{diff}"
    action = refusal or "If you meant the change, run `uv run poe surface` and commit it."
    listed = f"{describe(changes)}\n" if changes else ""
    return f"What a client sees no longer matches {SNAPSHOT}. {action}\n{listed}{diff}"


def _version_finding(recorded: Json, declared: Version, changes: list[Change]) -> str | None:
    """None when `declared` is enough for `changes`, else the instruction that fixes it."""
    before = parse_version(recorded.get(VERSION_KEY))
    if before is None:
        return None
    needed = needed_version(before, changes)
    if declared >= needed and declared >= before:
        return None
    level = Level.MAJOR if any(change.level is Level.MAJOR for change in changes) else Level.MINOR
    if not changes:
        return (
            f"{VERSION_KEY} is {declared}, below the {before} the snapshot was recorded at. "
            f"Set it back to {before} or higher in [tool.mcp-architecture] in pyproject.toml; "
            "a surface version is never lowered."
        )
    return (
        f"The change needs a {level.name} {VERSION_KEY} raise: the snapshot is at {before} and "
        f'pyproject.toml declares {declared}. Set `{VERSION_KEY} = "{needed}"` or higher under '
        f"[tool.mcp-architecture] in pyproject.toml, then run `uv run poe surface` again. "
        f"What changed:\n{describe(changes)}"
    )


def _invalid_version(value: JsonValue) -> str:
    return (
        f"Set `{VERSION_KEY}` under [tool.mcp-architecture] in pyproject.toml to a semver "
        f'MAJOR.MINOR.PATCH, such as "1.0.0", got {value!r}. It versions what a client reads, '
        "apart from the release version."
    )


def _read(snapshot: Path) -> Json | None:
    """The recorded surface, or None when there is none or it is not in this format."""
    if not snapshot.is_file():
        return None
    try:
        recorded = cast(JsonValue, json.loads(snapshot.read_text()))
    except json.JSONDecodeError:
        return None
    if isinstance(recorded, dict) and VERSION_KEY in recorded:
        return recorded
    return None


def _listed(item: BaseModel) -> dict[str, JsonValue]:
    return item.model_dump(mode="json", by_alias=True, exclude_none=True, exclude={"meta"})


async def _content_hash(client: Client[FastMCPTransport], uri: str) -> str:
    digest = hashlib.sha256()
    for content in await client.read_resource(uri):
        digest.update(
            (content.text if isinstance(content, TextResourceContents) else content.blob).encode()
        )
    return digest.hexdigest()
