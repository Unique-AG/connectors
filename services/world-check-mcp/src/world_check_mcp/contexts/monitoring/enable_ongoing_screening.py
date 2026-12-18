from mcp_observability import traced

from world_check_mcp.contexts.cases import get_case
from world_check_mcp.contexts.monitoring.models import OngoingScreening
from world_check_mcp.upstream import CaseBulkOngoingScreeningRequestInput
from world_check_mcp.upstream import CaseSystemId
from world_check_mcp.upstream import TOGGLE_ONGOING_SCREENING_BY_PROVIDER_TYPES
from world_check_mcp.upstream import ToggleOngoingScreeningByProviderTypesRequest
from world_check_mcp.upstream import Upstream
from world_check_mcp.upstream import WebApp


@traced(identifying=("case",), result=lambda r: {"enabled": r.enabled})
async def enable_ongoing_screening(
    *, upstream: Upstream, web_app: WebApp, case: str
) -> OngoingScreening:
    """Turn on WATCHLIST monitoring. An HTTP 200 body lists the cases LSEG did not update."""
    found = await get_case(upstream=upstream, case=case)
    result = await upstream.call(
        TOGGLE_ONGOING_SCREENING_BY_PROVIDER_TYPES,
        ToggleOngoingScreeningByProviderTypesRequest(
            body=CaseBulkOngoingScreeningRequestInput(
                case_system_ids=[CaseSystemId(found.case_system_id)],
                case_screening_state={"WATCHLIST": "ONGOING"},
            )
        ),
    )
    failed_cases = (result.failed_cases if result else None) or []
    summary = result.summary if result else None
    summary_rules_out_success = summary is not None and (
        bool(summary.failed) or summary.success == 0 or summary.total_cases == 0
    )
    if not failed_cases and not summary_rules_out_success:
        return OngoingScreening(
            case_system_id=found.case_system_id,
            url=web_app.case_page(found.case_system_id),
            enabled=True,
            provider_type="WATCHLIST",
            failures=[],
        )
    failures = [
        error.message or error.code or "LSEG did not enable monitoring."
        for failed in failed_cases
        for error in failed.errors or []
    ]
    return OngoingScreening(
        case_system_id=found.case_system_id,
        url=web_app.case_page(found.case_system_id),
        enabled=False,
        provider_type="WATCHLIST",
        failures=failures or ["LSEG did not enable monitoring."],
    )
