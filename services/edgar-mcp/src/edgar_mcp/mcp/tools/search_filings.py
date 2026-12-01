from datetime import date
from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.mcp.inputs.company import Company
from edgar_mcp.upstream import Upstream

_ERRORS = (contexts.CompanyNotFoundError, contexts.InvalidCursorError, contexts.MixedFormsError)


@tool(
    title="Search Filings",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
async def search_filings(
    *,
    query: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=2, max_length=200),
        Field(
            description='Words to find: "a phrase" in quotes, OR between alternatives, -word to '
            "leave one out; every other word must occur."
        ),
    ],
    companies: Annotated[
        list[Company] | None,
        Field(
            description="Only filings that list one of these, as filer or as the company an "
            "insider's Form 4 or a holder's Schedule 13G is about.",
            max_length=10,
        ),
    ] = None,
    forms: Annotated[
        list[str] | None,
        Field(
            description="Only these forms, e.g. `10-K`, `8-K`, `DEF 14A`; a form matches its "
            "amendments too; list an amendment such as `8-K/A` only with its own form, which "
            "it then adds nothing to, or with other amendments.",
            max_length=20,
        ),
    ] = None,
    since: Annotated[
        date | None, Field(description="Only filings filed on or after this day, `YYYY-MM-DD`.")
    ] = None,
    until: Annotated[
        date | None, Field(description="Only filings filed on or before this day.")
    ] = None,
    limit: Annotated[int, Field(ge=1, le=50, description="How many hits to return.")] = 20,
    cursor: Annotated[
        str | None,
        Field(
            description="The previous result's `next_cursor`, unchanged, with the same query "
            "and filters.",
            max_length=200,
        ),
    ] = None,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.SearchFilingsResult:
    """Search the full text of SEC filings since 2001, most relevant first; cite a hit by title."""
    try:
        return await contexts.search_filings(
            upstream=upstream,
            query=query,
            companies=companies or [],
            forms=forms or [],
            since=since,
            until=until,
            limit=limit,
            cursor=cursor,
        )
    except (*_ERRORS, contexts.SearchUnavailableError) as error:
        raise ToolError(str(error)) from None
