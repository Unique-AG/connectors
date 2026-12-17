"""The packaged agent skill: discovery, frontmatter, and that what it names exists."""

from pathlib import Path
import re
from typing import cast

from fastmcp import FastMCP
from fastmcp.client import Client
from fastmcp.skills.provider import SkillsDirectoryProvider
from pydantic import BaseModel
import pytest

import space_config_mcp
from tests.offline_server import build_server

SKILLS_ROOT = Path(space_config_mcp.__file__).parent / "skills"
MARKETPLACE = Path(__file__).resolve().parents[3] / ".claude-plugin" / "marketplace.json"
# Tolerate a missing root so a dropped skills directory fails the assertion below rather
# than erroring during collection.
SKILL_DIRS = sorted(path for path in SKILLS_ROOT.glob("*") if path.is_dir())
_SKILL_URI = "skill://unique-space-config-mcp/SKILL.md"
# Named in the skill, and in no tool's input or output schema.
_NOT_IN_A_SCHEMA = {"persisted", "mcp_servers_skipped", "modules_skipped"}


@pytest.fixture
def server() -> FastMCP:
    return build_server(auth_settings=None)


def test_package_directory_contains_at_least_one_skill() -> None:
    """Only src/ reaches the wheel, so a skill outside the package is absent at runtime."""
    assert SKILL_DIRS


@pytest.mark.skipif(not MARKETPLACE.exists(), reason="needs a repo checkout")
def test_marketplace_manifest_covers_the_packaged_skills() -> None:
    """Npx discovery reads only this manifest; a stale source finds nothing, with no error."""
    plugins = _Marketplace.model_validate_json(MARKETPLACE.read_text()).plugins
    declared = {(MARKETPLACE.parents[1] / plugin.source / "skills").resolve() for plugin in plugins}
    assert SKILLS_ROOT.resolve() in declared


def test_every_skill_folder_is_a_valid_agent_skill() -> None:
    """The provider refuses a skill whose name is not its folder's or that has no description."""
    SkillsDirectoryProvider(SKILLS_ROOT)


async def test_a_client_can_read_the_skill_from_the_server(server: FastMCP) -> None:
    async with Client(server) as client:
        listed = {str(resource.uri) for resource in await client.list_resources()}
        contents = await client.read_resource(_SKILL_URI)
    assert _SKILL_URI in listed
    assert "diff_snapshot" in "".join(getattr(part, "text", "") for part in contents)


async def test_the_server_instructions_point_at_the_skill(server: FastMCP) -> None:
    async with Client(server) as client:
        instructions = client.instructions
    assert instructions is not None
    assert _SKILL_URI in instructions


async def test_every_tool_and_field_the_skill_names_exists(server: FastMCP) -> None:
    """A renamed tool or field would leave the skill telling agents to call something absent."""
    body = (SKILLS_ROOT / "unique-space-config-mcp" / "SKILL.md").read_text()
    named = set(re.findall(r"`([a-z]+(?:_[a-z]+)+)(?:[=(`])", body)) - _NOT_IN_A_SCHEMA
    async with Client(server) as client:
        tools = await client.list_tools()
    known = {tool.name for tool in tools}
    for tool in tools:
        known |= _property_names(cast(object, tool.input_schema))
        known |= _property_names(cast(object, tool.output_schema))
    assert named - known == set()


def _property_names(schema: object) -> set[str]:
    """Every property name anywhere in a JSON schema, `$defs` included."""
    found: set[str] = set()
    if isinstance(schema, dict):
        for key, value in cast(dict[str, object], schema).items():
            if key == "properties" and isinstance(value, dict):
                found |= set(cast(dict[str, object], value))
            found |= _property_names(cast(object, value))
    elif isinstance(schema, list):
        for item in cast(list[object], schema):
            found |= _property_names(item)
    return found


class _Plugin(BaseModel):
    source: str


class _Marketplace(BaseModel):
    plugins: list[_Plugin]
