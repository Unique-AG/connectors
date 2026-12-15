"""The person a request names, as the reports and the network research both take them."""

from typing import ClassVar

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class Subject(BaseModel):
    """A person by name and place: these three fields and nothing else."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    first_name: str = Field(min_length=1)
    last_name: str = Field(min_length=1)
    location: str = Field(min_length=1)
