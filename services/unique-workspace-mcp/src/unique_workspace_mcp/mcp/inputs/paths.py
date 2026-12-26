from typing import Annotated

from pydantic import Field

Target = Annotated[
    str,
    Field(
        min_length=1,
        max_length=4096,
        description="The path from the root, e.g. `/Finance/Reports/q3.pdf`, or the id another "
        "tool gave (`scope_…` for a folder, `cont_…` for a file).",
    ),
]
NewPath = Annotated[
    str,
    Field(
        min_length=1,
        max_length=4096,
        description="The full path from the root, e.g. `/Finance/Reports/q3.pdf`.",
    ),
]
Destination = Annotated[
    str,
    Field(
        min_length=1,
        max_length=4096,
        description="An existing folder to put it into under its own name, or the full new path "
        "with the new name. A folder's id works too.",
    ),
]
Offset = Annotated[
    int, Field(ge=0, le=100_000, description="Where to go on from: next_offset of the last page.")
]
PageLimit = Annotated[int, Field(ge=1, le=100, description="How many to return at most.")]
