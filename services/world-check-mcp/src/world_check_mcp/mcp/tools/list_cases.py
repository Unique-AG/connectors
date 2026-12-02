from typing import Annotated

from fastmcp.dependencies import Depends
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

PageSize = Annotated[int, Field(ge=1, le=100, description="Cases per page. LSEG allows 1 to 100.")]
PageReference = Annotated[
    str | None,
    Field(description="next_page from the previous page. Keep the same group and limit."),
]


@tool(
    title="List Cases",
    description=(
        "List saved cases in one group, newest first.\n"
        "\n"
        "Pass next_page back as page_reference with the same group and limit."
    ),
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("group_id", "limit", "page_reference")
async def list_cases(
    group_id: GroupId,
    limit: PageSize = 25,
    page_reference: PageReference = None,
    *,
    upstream: Upstream = Depends(get_upstream),
    web_app: WebApp = Depends(get_web_app),
) -> contexts.CasePage:
    return await contexts.search_cases(
        upstream=upstream,
        web_app=web_app,
        group_id=group_id,
        limit=limit,
        page_reference=page_reference,
    )
