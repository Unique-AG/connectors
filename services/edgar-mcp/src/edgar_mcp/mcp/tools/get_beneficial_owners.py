from datetime import date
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


@tool(
    title="Get Beneficial Owners",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
async def get_beneficial_owners(
    *,
    company: Annotated[
        Company, Field(description="The company whose stock is held: ticker or CIK.")
    ],
    since: Annotated[
        date | None,
        Field(
            description="Only filings filed on or after this day, `YYYY-MM-DD`. Default: none, "
            "the newest filings whatever their age."
        ),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=25, description="How many holders to list.")] = 20,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.GetBeneficialOwnersResult:
    """List each 5% holder's latest Schedule 13D or 13G on a company, an exit too, largest first."""
    try:
        return await contexts.get_beneficial_owners(
            upstream=upstream,
            company=company,
            since=since,
            limit=limit,
        )
    except contexts.CompanyNotFoundError as error:
        raise ToolError(str(error)) from None
