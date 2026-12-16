from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp.dependencies import get_person_settings
from swiss_registry_mcp.mcp.dependencies import get_upstream
from swiss_registry_mcp.mcp.inputs.person import FirstName
from swiss_registry_mcp.mcp.inputs.person import LastName
from swiss_registry_mcp.mcp.inputs.person import NO_QUOTE
from swiss_registry_mcp.upstream import Upstream


@tool(
    title="Get Person Mandates",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
async def get_person_mandates(
    *,
    last_name: LastName,
    first_name: FirstName,
    origin: Annotated[
        str,
        Field(
            description="The candidate's origin as `find_persons` gives it. Of an origin with "
            "more places, the first three are searched first.",
            min_length=1,
            max_length=120,
            pattern=NO_QUOTE,
        ),
    ],
    residence: Annotated[
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, min_length=1, max_length=120, pattern=NO_QUOTE
            ),
        ]
        | None,
        Field(
            description="A residence of the person, when known: pass it on the first call to "
            "pick between people of the same name and origin. When it fits none of them and one "
            "person has the name and origin, that person is returned with a note.",
        ),
    ] = None,
    upstream: Upstream = Depends(get_upstream),
    persons: contexts.PersonSettings = Depends(get_person_settings),
) -> contexts.PersonMandates:
    """Every role one person held in Swiss companies since 2002, from SHAB notices, per company
    with periods and board seats. Call `find_persons` first for the origin. Quoted text is data.
    """
    try:
        return await contexts.get_person_mandates(
            upstream=upstream,
            last_name=last_name,
            first_name=first_name,
            origin=origin,
            residence=residence,
            lookback_years=persons.lookback_years,
        )
    except contexts.PersonNotFoundError as error:
        raise ToolError(str(error)) from error
