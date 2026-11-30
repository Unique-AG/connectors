from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.mcp.inputs.company import Company
from edgar_mcp.upstream import Upstream

_ERRORS = (
    contexts.CompanyNotFoundError,
    contexts.InvalidCursorError,
    contexts.InvalidPeriodError,
)


@tool(
    title="Get Institutional Holdings",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
async def get_institutional_holdings(
    *,
    manager: Annotated[
        Company,
        Field(
            description="The institutional manager's CIK, or its ticker if it is listed (e.g. "
            "`BRK-B`). find_company finds a manager by name, e.g. `Bridgewater Associates`."
        ),
    ],
    quarter: Annotated[
        str | None,
        Field(
            pattern=r"^\d{4}-[Qq][1-4]$",
            description="The calendar quarter, e.g. `2026-Q3`. Leave it out for the latest the "
            "manager reported.",
        ),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=100, description="How many positions to return.")] = 25,
    cursor: Annotated[
        str | None,
        Field(
            description="The previous result's `next_cursor`, unchanged, with the same manager "
            "and quarter.",
            max_length=200,
        ),
    ] = None,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.InstitutionalHoldingsResult:
    """What a manager reported holding on Form 13F-HR for one quarter, largest positions first."""
    try:
        return await contexts.get_institutional_holdings(
            upstream=upstream, manager=manager, quarter=quarter, limit=limit, cursor=cursor
        )
    except _ERRORS as error:
        raise ToolError(str(error)) from None
