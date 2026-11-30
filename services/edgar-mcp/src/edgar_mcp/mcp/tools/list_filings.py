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
    title="List Filings",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("forms", "since", "until", "cursor", "limit")
async def list_filings(
    *,
    company: Company,
    forms: Annotated[
        list[str] | None,
        Field(
            description="Forms to list, e.g. `10-K` and `8-K`; a form matches its "
            "amendments too (`10-K` also lists `10-K/A`). Common ones: 10-K and 10-Q (annual "
            "and quarterly reports), 8-K (material events), DEF 14A (proxy), 4 (insider "
            "trades), SC 13D and SC 13G (5% holders, named SCHEDULE 13D and SCHEDULE 13G "
            "since 2025; either name lists both), S-1 (registration), 20-F (foreign annual "
            "report). Leave it out for every form.",
            max_length=20,
        ),
    ] = None,
    since: Annotated[
        date | None, Field(description="Only filings filed on or after this day, `YYYY-MM-DD`.")
    ] = None,
    until: Annotated[
        date | None,
        Field(description="Only filings filed on or before this day, `YYYY-MM-DD`."),
    ] = None,
    cursor: Annotated[
        str | None,
        Field(
            description="The previous result's `next_cursor`, unchanged, to list the filings "
            "after it. Pass the same other arguments.",
            max_length=100,
        ),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=50, description="How many filings to list.")] = 20,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.ListFilingsResult:
    """List a company's SEC filings, newest first, each with its form, dates, 8-K items and
    links on sec.gov.

    Call it for questions such as "Apple's 8-Ks this year" or "Tesla's latest 10-K", and to find
    the accession number get_filing takes. `form_counts` counts every form in the filings read.
    """
    try:
        return await contexts.list_filings(
            upstream=upstream,
            company=company,
            forms=forms,
            since=since,
            until=until,
            cursor=cursor,
            limit=limit,
        )
    except (contexts.CompanyNotFoundError, contexts.InvalidCursorError) as error:
        raise ToolError(str(error)) from error
