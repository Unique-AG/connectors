from typing import Annotated

from pydantic import Field
from pydantic import StringConstraints

Company = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=20),
    Field(
        description="A ticker such as `AAPL`, `BRK.B` or the fund `VTSAX`, or a CIK such as "
        "`320193`. find_company gives both for a name."
    ),
]
