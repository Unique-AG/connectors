"""The person a request is about, by name and place or by an id an earlier answer gave."""

from typing import ClassVar

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


def person_fields(person: Subject | str) -> dict[str, str]:
    """`person` as the space's skill reads them in a request."""
    if isinstance(person, str):
        return {"client": person}
    return {
        "first_name": person.first_name,
        "last_name": person.last_name,
        "location": person.location,
    }


class Subject(BaseModel):
    """A person by name and place: these three fields and nothing else."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    first_name: str = Field(min_length=1)
    last_name: str = Field(min_length=1)
    location: str = Field(min_length=1)
