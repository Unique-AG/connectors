from pydantic import BaseModel
from pydantic import Field


class ListedSpace(BaseModel):
    """A Unique space."""

    id: str = Field(description="The space's id, for ask_space.")
    name: str = Field(description="The space's name.")
    description: str = Field(
        description="What it is for, as its owner describes it. Empty when they did not."
    )
    tool: str | None = Field(
        description="The space's own tool. Null when it has none: use ask_space."
    )


class SpaceList(BaseModel):
    """One page of the user's spaces."""

    spaces: list[ListedSpace] = Field(description="Pinned spaces first, then the last used.")
    next_offset: int | None = Field(
        description="Pass it as offset for the next page. Null on the last one."
    )
