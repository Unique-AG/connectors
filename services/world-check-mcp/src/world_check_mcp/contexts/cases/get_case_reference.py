from mcp_observability import traced

from world_check_mcp.contexts.cases.errors import CaseNotFoundError
from world_check_mcp.contexts.cases.models import CaseReferenceDetails
from world_check_mcp.upstream import GET_CASE_REFERENCE
from world_check_mcp.upstream import GetCaseReferencePath
from world_check_mcp.upstream import GetCaseReferenceRequest
from world_check_mcp.upstream import Upstream
from world_check_mcp.upstream import UpstreamError


@traced(identifying=("case_id",))
async def get_case_reference(*, upstream: Upstream, case_id: str) -> CaseReferenceDetails:
    """The internal caseSystemId for an external caseId."""
    try:
        reference = await upstream.call(
            GET_CASE_REFERENCE, GetCaseReferenceRequest(path=GetCaseReferencePath(case_id=case_id))
        )
    except UpstreamError as error:
        if error.status_code == 404:
            raise CaseNotFoundError(case=case_id) from error
        raise
    return CaseReferenceDetails(case_id=reference.case_id, case_system_id=reference.case_system_id)
