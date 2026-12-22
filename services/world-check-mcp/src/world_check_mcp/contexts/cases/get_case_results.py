from mcp_observability import traced

from world_check_mcp.contexts.cases.get_case import get_case
from world_check_mcp.contexts.cases.models import CaseResults
from world_check_mcp.contexts.cases.models import Match
from world_check_mcp.upstream import GET_RESULTS
from world_check_mcp.upstream import GetResultsPath
from world_check_mcp.upstream import GetResultsRequest
from world_check_mcp.upstream import next_page
from world_check_mcp.upstream import PaginationReferenceRequestInput
from world_check_mcp.upstream import ResultsFilterRequestInput
from world_check_mcp.upstream import Upstream
from world_check_mcp.upstream import WebApp


@traced(
    arguments=("limit", "page_reference"),
    identifying=("case",),
    result=lambda r: {"matches": len(r.matches)},
)
async def get_case_results(
    *,
    upstream: Upstream,
    web_app: WebApp,
    case: str,
    limit: int = 50,
    page_reference: str | None = None,
    expression: str | None = None,
) -> CaseResults:
    """Match facts for an internal caseSystemId, or an external caseId when that misses."""
    resolved = await get_case(upstream=upstream, case=case)
    found = await upstream.call(
        GET_RESULTS,
        GetResultsRequest(
            path=GetResultsPath(case_system_id=resolved.case_system_id),
            body=ResultsFilterRequestInput(
                filter=expression,
                pagination=PaginationReferenceRequestInput(
                    items_per_page=limit, page_reference=page_reference
                ),
            ),
        ),
    )
    return CaseResults(
        case_system_id=resolved.case_system_id,
        case_name=resolved.name,
        matches_page=web_app.matches_page(resolved.case_system_id),
        matches=[
            Match(
                result_id=result.result_id,
                name=result.matched_term,
                reference_id=result.reference_id,
                provider_type=result.provider_type,
                match_strength=result.match_strength,
                submitted_term=result.submitted_term,
                url=web_app.record_page(result.reference_id) if result.reference_id else None,
            )
            for result in found.results
        ],
        next_page=next_page(found.pagination),
    )
