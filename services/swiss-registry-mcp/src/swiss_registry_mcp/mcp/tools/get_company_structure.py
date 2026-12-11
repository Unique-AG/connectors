from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp.dependencies import get_upstream
from swiss_registry_mcp.mcp.inputs.identifiers import Uid
from swiss_registry_mcp.upstream import Upstream

# Each branch on the page costs Zefix one more request.
MAX_LIMIT = 25
# More than any company lists. It refuses a hallucinated offset before Zefix is asked.
MAX_OFFSET = 5000


@tool(
    title="Get Company Structure",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("active_only", "offset", "limit")
async def get_company_structure(
    *,
    uid: Uid,
    active_only: Annotated[
        bool, Field(description="Leave out deleted branches. Those in liquidation stay.")
    ] = True,
    offset: Annotated[
        int,
        Field(
            description="How many branches to skip: 0, then `offset + limit`.",
            ge=0,
            le=MAX_OFFSET,
        ),
    ] = 0,
    limit: Annotated[int, Field(description="Branches per page.", ge=1, le=MAX_LIMIT)] = 10,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.CompanyStructure:
    """A Swiss company's head office and its branches, each with its address. Give the UID of
    the head office or of any branch. `total_branches` counts the branches `active_only` keeps.
    """
    try:
        return await contexts.get_company_structure(
            upstream=upstream, uid=uid, active_only=active_only, offset=offset, limit=limit
        )
    except contexts.CompanyNotFoundError as error:
        raise ToolError(str(error)) from error
