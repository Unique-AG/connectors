from datetime import datetime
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
from world_check_mcp.upstream import Upstream
from world_check_mcp.upstream import WebApp

When = Annotated[
    datetime | None, Field(description="Timezone-aware timestamp. Reuse it when paging.")
]
PageSize = Annotated[int, Field(ge=1, le=100, description="Updates per page.")]
PageReference = Annotated[str | None, Field(description="next_page from the previous page.")]


@tool(
    title="Get Ongoing Screening Updates",
    description=(
        "Poll WATCHLIST monitoring updates. Defaults to the last 24 hours. LSEG keeps 30 "
        "days.\n"
        "\n"
        "No updates returns an empty list. Reuse window.since, window.until, and the other "
        "criteria with next_page. This does not acknowledge updates."
    ),
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("group_id", "limit", "page_reference", identifying=("case",))
async def get_ogs_updates(
    since: When = None,
    until: When = None,
    group_id: Annotated[str | None, Field(description="Limit updates to this group.")] = None,
    *,
    case: Annotated[
        str | None,
        Field(description="Internal caseSystemId or exact external caseId."),
    ] = None,
    limit: PageSize = 25,
    page_reference: PageReference = None,
    upstream: Upstream = Depends(get_upstream),
    web_app: WebApp = Depends(get_web_app),
) -> contexts.OgsPage:
    try:
        return await contexts.get_ogs_updates(
            upstream=upstream,
            web_app=web_app,
            since=since,
            until=until,
            group_id=group_id,
            case=case,
            limit=limit,
            page_reference=page_reference,
        )
    except contexts.CaseNotFoundError as error:
        raise ToolError(str(error)) from error
    except contexts.MonitoringError as error:
        raise ToolError(str(error)) from error
