from pydantic import BaseModel
from pydantic import Field

from unique_workspace_mcp.contexts import MemorySwitch
from unique_workspace_mcp.contexts import Surroundings


class SpaceTool(BaseModel):
    """A space with a tool of its own."""

    name: str = Field(description="The space's name.")
    tool: str = Field(description="The tool that asks it.")


class WhoAmI(Surroundings):
    """The signed-in user, where their files are, and which spaces they have."""

    spaces: list[SpaceTool] = Field(description="The spaces with a tool, pinned and recent first.")
    more_spaces: int = Field(description="How many more there are. List them with list_spaces.")
    memory: MemorySwitch = Field(
        description="Whether read_memory and write_memory work. The company and the user can each "
        "switch memory off in Unique. `unavailable`: this server could not find out."
    )
