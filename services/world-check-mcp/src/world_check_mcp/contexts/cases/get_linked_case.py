from mcp_observability import traced

from world_check_mcp.contexts.cases.get_case import get_case
from world_check_mcp.contexts.cases.models import LinkedCase
from world_check_mcp.upstream import Upstream
from world_check_mcp.upstream import WebApp


@traced(arguments=("case",), result=lambda d: {"entity_type": d.entity_type})
async def get_linked_case(*, upstream: Upstream, web_app: WebApp, case: str) -> LinkedCase:
    """`get_case`, with the page that opens the case in World-Check One."""
    details = await get_case(upstream=upstream, case=case)
    return LinkedCase.model_validate(
        {**details.model_dump(), "url": web_app.case_page(details.case_system_id)}
    )
