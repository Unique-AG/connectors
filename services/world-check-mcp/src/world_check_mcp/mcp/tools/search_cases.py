from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field

from world_check_mcp import contexts
from world_check_mcp.mcp.dependencies import get_upstream
from world_check_mcp.mcp.dependencies import get_web_app
from world_check_mcp.mcp.inputs.identifiers import GroupId
from world_check_mcp.upstream import Upstream
from world_check_mcp.upstream import WebApp

Expression = Annotated[
    str, Field(min_length=1, max_length=8000, description="LSEG FIQL expression.")
]
PageSize = Annotated[int, Field(ge=1, le=100, description="Cases per page. LSEG allows 1 to 100.")]
PageReference = Annotated[
    str | None,
    Field(description="next_page from the previous page. Keep every search criterion."),
]


@tool(
    title="Search Cases",
    description=(
        "Search saved cases in one group with LSEG FIQL, for example query "
        'primaryName=="John Smith".\n'
        "\n"
        "Use get_reference_data kind search_filters for the fields. Quote values that "
        "contain reserved characters. To look up one case by its caseId, use "
        "get_case_reference instead. The group filter is always added."
    ),
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("group_id", "search_mode", "limit")
async def search_cases(
    group_id: GroupId,
    query: Annotated[
        Expression | None, Field(description='FIQL query, such as primaryName=="Ada".')
    ] = None,
    expression: Annotated[
        Expression | None, Field(description="Extra FIQL filter. The group filter is always added.")
    ] = None,
    *,
    search_mode: Annotated[
        contexts.SearchMode,
        Field(description="DEFAULT, BEGINS_WITH, EXACT, or CONTAINS. EXACT matches a caseId."),
    ] = "DEFAULT",
    limit: PageSize = 25,
    page_reference: PageReference = None,
    upstream: Upstream = Depends(get_upstream),
    web_app: WebApp = Depends(get_web_app),
) -> contexts.CasePage:
    try:
        return await contexts.search_cases(
            upstream=upstream,
            web_app=web_app,
            group_id=group_id,
            query=query,
            expression=expression,
            search_mode=search_mode,
            limit=limit,
            page_reference=page_reference,
        )
    except contexts.CaseSearchError as error:
        raise ToolError(str(error)) from error
