from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import StringConstraints

from referrals_mcp import contexts

# One line of visible text. A name or a place never needs a control character, a line or
# paragraph separator, or a bidirectional override, which could hide text from a reviewer, and
# a request line that ends early cannot add one of its own.
_ONE_LINE = r"^[^\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]+$"

# Room for a long name or place, and little for anything else about the person.
_NAME = StringConstraints(strip_whitespace=True, min_length=1, max_length=50, pattern=_ONE_LINE)
_PLACE = StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=_ONE_LINE)

type FirstName = Annotated[
    str,
    _NAME,
    Field(
        description="The person's first name, with any middle names, e.g. `Jane`. Only the name."
    ),
]
type LastName = Annotated[
    str, _NAME, Field(description="The person's last name, e.g. `Smith`. Only the name.")
]
type Location = Annotated[
    str,
    _PLACE,
    Field(
        description="The person's town and country, e.g. `Zurich, Switzerland`; one of the two "
        "will do. Never a company, nor anything else about the person."
    ),
]

type LeadIdOrName = Annotated[
    str,
    # Room for a first and a last name.
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=_ONE_LINE),
    Field(
        description="The lead's `cn-…` id from the network's leads, or their first and last "
        "name. Nothing else about them."
    ),
]


class PersonByName(BaseModel):
    """The person by name and place, for a first request."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    type: Literal["name"] = Field(description="`name`: the person by name and place.")
    first_name: FirstName
    last_name: LastName
    location: Location


class PersonById(BaseModel):
    """The person by an id an earlier network result gave."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    type: Literal["id"] = Field(description="`id`: the person by an earlier result's id.")
    client_id: str = Field(
        pattern=r"^(cw|nc)-[a-z0-9]{6}$",
        description="A client's `cw-…` id, or the `nc-…` id of the candidate the user chose.",
    )


type Person = Annotated[
    PersonByName | PersonById,
    Field(
        discriminator="type",
        description='Who the request is about: `{"type": "name", "first_name": …, '
        '"last_name": …, "location": …}`, or `{"type": "id", "client_id": …}` once '
        "an earlier result gave an id.",
    ),
]


def client_of(person: PersonByName | PersonById) -> contexts.Subject | str:
    if isinstance(person, PersonById):
        return person.client_id
    return contexts.Subject(
        first_name=person.first_name, last_name=person.last_name, location=person.location
    )
