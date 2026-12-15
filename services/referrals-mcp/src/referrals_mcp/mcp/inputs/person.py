from typing import Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field
from pydantic import StringConstraints

from referrals_mcp import contexts

# One line of visible text. A name or a place never needs a control character, a line or
# paragraph separator, or a bidirectional override, which could hide text from a reviewer, and
# a request line that ends early cannot add one of its own.
_ONE_LINE = r"^[^\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]+$"

type OneLine = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=_ONE_LINE)
]
type LongLine = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=_ONE_LINE)
]

type FirstName = Annotated[
    OneLine, Field(description="The person's first name, with any middle names, e.g. `Jane`.")
]
type LastName = Annotated[OneLine, Field(description="The person's last name, e.g. `Smith`.")]
type Location = Annotated[
    OneLine,
    Field(
        description="Where the person lives or works, as the user gave it: a city, a region or "
        "a country, e.g. `Zurich, Switzerland`."
    ),
]
type ClientId = Annotated[
    str,
    Field(
        pattern=r"^(cw|nc)-[a-z0-9]{6}$",
        description="An id an earlier network result gave: a client's `cw-…`, or the `nc-…` of "
        "the candidate the user chose.",
    ),
]


def client_of(
    *,
    client_id: str | None,
    first_name: str | None,
    last_name: str | None,
    location: str | None,
) -> contexts.Subject | str:
    """The person a network request names: by id, or by name and place, never both."""
    names = (first_name, last_name, location)
    if client_id is not None:
        if any(part is not None for part in names):
            raise ToolError("Give client_id, or first_name, last_name and location, not both.")
        return client_id
    if first_name is None or last_name is None or location is None:
        raise ToolError("Give client_id, or all of first_name, last_name and location.")
    return contexts.Subject(first_name=first_name, last_name=last_name, location=location)
