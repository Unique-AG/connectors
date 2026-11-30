from datetime import date
from datetime import timedelta
from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.mcp.inputs.company import Company
from edgar_mcp.upstream import Upstream

_TWO_YEARS = timedelta(days=730)


@tool(
    title="Get Beneficial Owners",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("since", "limit")
async def get_beneficial_owners(
    *,
    company: Annotated[
        Company, Field(description="The company whose stock is held: ticker or CIK.")
    ],
    since: Annotated[
        date | None,
        Field(
            description="Only filings filed on or after this day, `YYYY-MM-DD`. Default: 2 "
            "years ago."
        ),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=25, description="How many holders to list.")] = 20,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.GetBeneficialOwnersResult:
    """List who reported owning more than 5% of a company on Schedule 13D or 13G, each
    holder's latest filing, largest stake first.

    13D holders may seek to influence the company; 13G holders are passive. Each stake is as of
    the date the holder reported it. Older free-text filings are listed with `structured: false`
    and no percent: read them with get_filing.
    """
    try:
        return await contexts.get_beneficial_owners(
            upstream=upstream,
            company=company,
            since=since or date.today() - _TWO_YEARS,
            limit=limit,
        )
    except contexts.CompanyNotFoundError as error:
        raise ToolError(str(error)) from error
