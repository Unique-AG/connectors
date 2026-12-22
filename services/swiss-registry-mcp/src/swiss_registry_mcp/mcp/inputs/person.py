from typing import Annotated

from pydantic import Field
from pydantic import StringConstraints

# The tools search for a quoted phrase, so a quote would end it.
NO_QUOTE = r'^[^"]+$'
_NAME = StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=NO_QUOTE)

LastName = Annotated[
    str, _NAME, Field(description='The last name as the register writes it, such as "Muster".')
]
FirstName = Annotated[
    str,
    _NAME,
    Field(
        description='The first given name, such as "Hans", or all given names in order, such as '
        '"Hans Rudolf", to tell apart people whose names differ after the first.'
    ),
]
