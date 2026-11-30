from datetime import date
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


@tool(
    title="Get Insider Transactions",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("since", "until", "filings")
async def get_insider_transactions(
    *,
    company: Annotated[
        Company, Field(description="The company whose stock was traded: ticker or CIK.")
    ],
    since: Annotated[
        date | None, Field(description="Only forms filed on or after this day, `YYYY-MM-DD`.")
    ] = None,
    until: Annotated[
        date | None, Field(description="Only forms filed on or before this day.")
    ] = None,
    filings: Annotated[
        int,
        Field(
            ge=1,
            le=20,
            description="How many Form 3, 4 and 5 filings to read in this call, newest first. "
            "Each is one request to the SEC.",
        ),
    ] = 10,
    cursor: Annotated[
        str | None,
        Field(
            description="A `next_cursor` from a previous call, unchanged, with the same `since`.",
            max_length=200,
        ),
    ] = None,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.GetInsiderTransactionsResult:
    """List insider purchases, sales, grants and option exercises that officers, directors and
    10% owners reported on Forms 3, 4 and 5 for a company, newest filing first.

    Each transaction has its code (`S` sale, `P` purchase, `A` grant, `M` exercise, `F` tax
    withholding, `G` gift), shares, price and holding after, with a link to the form. A call
    reads up to `filings` forms; follow `next_cursor` for older ones.
    """
    try:
        return await contexts.get_insider_transactions(
            upstream=upstream,
            company=company,
            since=since,
            until=until,
            filings=filings,
            cursor=cursor,
        )
    except (contexts.CompanyNotFoundError, contexts.InvalidInsiderCursorError) as error:
        raise ToolError(str(error)) from error
