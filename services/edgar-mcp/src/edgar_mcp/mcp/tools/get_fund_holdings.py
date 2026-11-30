from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.upstream import Upstream

_ERRORS = (
    contexts.CompanyNotFoundError,
    contexts.FundNotFoundError,
    contexts.InvalidCursorError,
    contexts.InvalidPeriodError,
)


@tool(
    title="Get Fund Holdings",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("quarter", "limit")
async def get_fund_holdings(
    *,
    fund: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=20),
        Field(
            description="The fund: a share class's ticker such as `VOO` or `SPY`, the SEC's "
            "series id such as `S000002839`, or the CIK of a trust that is one fund. "
            "find_company gives a fund's ticker and series id."
        ),
    ],
    quarter: Annotated[
        str | None,
        Field(
            pattern=r"^\d{4}-[Qq][1-4]$",
            description="The calendar quarter, e.g. `2026-Q3`. Leave it out for the latest report.",
        ),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=100, description="How many holdings to return.")] = 25,
    cursor: Annotated[
        str | None,
        Field(
            description="The previous result's `next_cursor`, unchanged, with the same fund and "
            "quarter.",
            max_length=200,
        ),
    ] = None,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.FundHoldingsResult:
    """A mutual fund's or ETF's portfolio from its Form N-PORT-P, largest holdings first, with
    its net assets and each holding's share of them.

    Call it for questions such as "Top holdings of SPY" or "How much Nvidia does VOO hold?".
    Reports are public for each fiscal quarter's last month, up to 60 days after it. Cite the
    result by its filing's title and url.
    """
    try:
        return await contexts.get_fund_holdings(
            upstream=upstream, fund=fund, quarter=quarter, limit=limit, cursor=cursor
        )
    except _ERRORS as error:
        raise ToolError(str(error)) from error
