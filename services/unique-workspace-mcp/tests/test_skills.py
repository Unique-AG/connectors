import json
from pathlib import Path
from typing import cast

from fastmcp import Client
from fastmcp.client.transports import FastMCPTransport

import unique_workspace_mcp

SKILLS = Path(unique_workspace_mcp.__file__).parent / "skills"
MARKETPLACE = Path(__file__).resolve().parents[3] / ".claude-plugin" / "marketplace.json"


async def test_ships_the_skill_and_names_only_tools_it_has(
    client: Client[FastMCPTransport],
) -> None:
    (skill,) = await client.read_resource("skill://unique-workspace-mcp/SKILL.md")
    text = getattr(skill, "text", "")
    tools = {tool.name for tool in await client.list_tools()}

    assert text.startswith("---\nname: unique-workspace-mcp\n")
    assert {name for name in tools if f"`{name}`" in text} == tools


def test_the_marketplace_lists_the_skill() -> None:
    marketplace = cast(dict[str, list[dict[str, str]]], json.loads(MARKETPLACE.read_text()))

    sources = [plugin["source"] for plugin in marketplace["plugins"]]
    assert SKILLS in {MARKETPLACE.parents[1] / source / "skills" for source in sources}
