from typing import Annotated

from pydantic import Field

type NetworkId = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z0-9_-]+={0,2}$",
        max_length=4096,
        description="The network_id of a finished research_network or research_lead result.",
    ),
]
type PeopleOffset = Annotated[
    int,
    Field(ge=0, description="How many people to skip: 0, or a result's next_offset."),
]
type PeopleLimit = Annotated[
    int,
    Field(
        ge=1,
        le=100,
        description="How many people to return, at most 100: more would pass a client's limit "
        "on a tool result.",
    ),
]
type RecordsOffset = Annotated[
    int,
    Field(ge=0, description="How many records to skip: 0, or a result's next_offset."),
]
type RecordsLimit = Annotated[
    int,
    Field(
        ge=1,
        le=50,
        description="How many records to return, at most 50: more could pass a client's limit "
        "on a tool result.",
    ),
]
type LeadId = Annotated[
    str,
    Field(
        pattern=r"^cn-[A-Za-z0-9_-]{1,64}$",
        description="The lead's `cn-…` id, as the network's leads give it.",
    ),
]
