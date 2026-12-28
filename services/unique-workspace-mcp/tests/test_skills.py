import json
from pathlib import Path
from typing import cast

from fastmcp import Client
from fastmcp.client.transports import FastMCPTransport

import unique_workspace_mcp

SKILLS = Path(unique_workspace_mcp.__file__).parent / "skills"
MARKETPLACE = Path(__file__).resolve().parents[3] / ".claude-plugin" / "marketplace.json"


async def test_serves_each_skill_as_a_resource_and_through_the_tool(
    client: Client[FastMCPTransport],
) -> None:
    (tool,) = [tool for tool in await client.list_tools() if tool.name == "read_skill"]
    names = cast(dict[str, dict[str, list[str]]], tool.input_schema["properties"])["name"]["enum"]
    assert set(names) == {folder.name for folder in SKILLS.iterdir()}

    for name in names:
        (skill,) = await client.read_resource(f"skill://{name}/SKILL.md")
        text = getattr(skill, "text", "")
        read = await client.call_tool("read_skill", {"name": name})

        assert text.startswith(f"---\nname: {name}\n")
        assert cast(dict[str, str], read.structured_content)["result"] == text


async def test_the_skills_explain_every_tool(client: Client[FastMCPTransport]) -> None:
    text = "".join(path.read_text() for path in SKILLS.glob("*/SKILL.md"))
    tools = {tool.name for tool in await client.list_tools()}

    assert {name for name in tools if f"`{name}`" in text} == tools


def test_the_marketplace_lists_the_skill() -> None:
    marketplace = cast(dict[str, list[dict[str, str]]], json.loads(MARKETPLACE.read_text()))

    sources = [plugin["source"] for plugin in marketplace["plugins"]]
    assert SKILLS in {MARKETPLACE.parents[1] / source / "skills" for source in sources}
