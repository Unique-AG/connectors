from pathlib import Path
from typing import Annotated, Literal

from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

_SKILLS = Path(__file__).parents[2] / "skills"


@tool(
    title="Read a Skill",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
async def read_skill(
    *,
    name: Annotated[
        Literal[
            "unique-workspace-mcp",
            "unique-search",
            "unique-files",
            "unique-spaces",
            "unique-memory",
            "unique-schedules",
        ],
        Field(
            description="`unique-search` to answer from documents, `unique-files` to find, read, "
            "transfer and change files, `unique-spaces` to delegate to a space, "
            "`unique-schedules` to have a space do something regularly, "
            "`unique-memory` before changing what Unique remembers about the user, "
            "`unique-workspace-mcp` for an overview."
        ),
    ],
) -> str:
    """Read how to use these tools well. Do so once before the first call for a kind of job.

    Not needed when the client has already loaded the skill of that name.
    """
    return (_SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
