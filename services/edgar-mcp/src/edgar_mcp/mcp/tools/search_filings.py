from datetime import date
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
from edgar_mcp.mcp.inputs.company import Company
from edgar_mcp.upstream import Upstream

_ERRORS = (
    contexts.CompanyNotFoundError,
    contexts.InvalidCursorError,
    contexts.SearchUnavailableError,
)


@tool(
    title="Search Filings",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("forms", "since", "until", "limit")
async def search_filings(
    *,
    query: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=2, max_length=200),
        Field(
            description='Words to find. Put a phrase in double quotes ("material weakness"), '
            "write OR between alternatives, and -word to leave a word out. Every other word must "
            "occur."
        ),
    ],
    companies: Annotated[
        list[Company] | None,
        Field(description="Only filings by these filers.", max_length=10),
    ] = None,
    forms: Annotated[
        list[str] | None,
        Field(
            description="Only these forms, e.g. `10-K`, `8-K`, `DEF 14A`; a form matches its "
            "amendments too.",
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
    """Search the full text of SEC filings since 2001, documents and exhibits alike, as the
    SEC's own full-text search does, most relevant first.

    Call it for questions such as "10-Ks since 2025 that mention a material weakness" or "8-Ks
    that mention a cyber incident". A hit names the filing and the document that matched; read
    the passage with get_filing, passing the hit's `document` and the phrase as `find`. Cite a
    hit by its title and url.
    """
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
    except _ERRORS as error:
        raise ToolError(str(error)) from error
