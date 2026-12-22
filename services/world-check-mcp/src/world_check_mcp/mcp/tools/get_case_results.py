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
from world_check_mcp.mcp.inputs.identifiers import CaseArgument
from world_check_mcp.upstream import Upstream
from world_check_mcp.upstream import WebApp

PageSize = Annotated[int, Field(ge=1, le=100, description="Matches per page.")]
PageReference = Annotated[
    str | None,
    Field(description="next_page from the previous page. Keep the case, filter, and limit."),
]
Expression = Annotated[
    str,
    Field(
        min_length=1,
        max_length=8000,
        description="Optional FIQL filter, such as matchStrength==EXACT.",
    ),
]


@tool(
    title="Get Case Results",
    description=(
        "Get paginated match facts by internal caseSystemId or exact external caseId.\n"
        "\n"
        "reference_id identifies a profile. result_id identifies the match on this case."
    ),
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("limit", "page_reference", identifying=("case",))
async def get_case_results(
    case: CaseArgument,
    limit: PageSize = 50,
    page_reference: PageReference = None,
    *,
    expression: Annotated[
        Expression | None, Field(description="Optional FIQL filter, such as matchStrength==EXACT.")
    ] = None,
    upstream: Upstream = Depends(get_upstream),
    web_app: WebApp = Depends(get_web_app),
) -> contexts.CaseResults:
    try:
        return await contexts.get_case_results(
            upstream=upstream,
            web_app=web_app,
            case=case,
            limit=limit,
            page_reference=page_reference,
            expression=expression,
        )
    except contexts.CaseNotFoundError as error:
        raise ToolError(str(error)) from error
