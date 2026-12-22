from mcp_observability import traced

from world_check_mcp.contexts.attribution import AttributionError
from world_check_mcp.contexts.attribution import reviewer_note
from world_check_mcp.contexts.cases import get_case
from world_check_mcp.contexts.pages import all_case_results
from world_check_mcp.contexts.pages import ResultPageError
from world_check_mcp.contexts.passport.errors import PassportError
from world_check_mcp.contexts.passport.models import PassportMrz
from world_check_mcp.contexts.passport.models import PassportVerification
from world_check_mcp.contexts.passport.models import PassportVerificationPlan
from world_check_mcp.contexts.passport.models import PassportVerificationRequest
from world_check_mcp.persistence import CaseLease
from world_check_mcp.persistence import CaseLocks
from world_check_mcp.upstream import MRZ_DATA_VALIDATION
from world_check_mcp.upstream import MrzDataValidationPath
from world_check_mcp.upstream import MrzDataValidationRequest
from world_check_mcp.upstream import MRZResolutionRequestInput
from world_check_mcp.upstream import Upstream
from world_check_mcp.upstream import WebApp

_GUIDANCE = (
    "Inspect get_case_audit_events for the verification. "
    "A new verification requires rescreen_case first. "
    "A matching MRZ is not proof of authenticity or ownership."
)


@traced(arguments=("request.mrz_matched",), identifying=("request.case",))
async def prepare_passport_verification(
    *,
    upstream: Upstream,
    request: PassportVerificationRequest,
    actor: str,
) -> PassportVerificationPlan:
    """The MRZ lines and note a person must approve. This does not write."""
    case = await get_case(upstream=upstream, case=request.case)
    if "PASSPORT_CHECK" not in case.provider_types:
        raise PassportError("The case is not configured for Passport Check.")
    try:
        results = await all_case_results(upstream=upstream, case_system_id=case.case_system_id)
    except ResultPageError as error:
        raise PassportError(f"{error} No verification was saved.") from error
    lines = tuple(
        PassportMrz(
            result_id=item.result_id,
            mrz_line_1=item.mrz_line_1,
            mrz_line_2=item.mrz_line_2,
            mrz_line_3=item.mrz_line_3,
        )
        for item in results
        if item.provider_type == "PASSPORT_CHECK"
    )
    if not any(line.mrz_line_1 for line in lines):
        raise PassportError(
            "No generated passport MRZ was found. Screen or rescreen the case before verification."
        )
    try:
        note = reviewer_note(note=request.note, actor=actor)
    except AttributionError as error:
        raise PassportError(str(error)) from error
    return PassportVerificationPlan(
        case_system_id=case.case_system_id,
        case_id=case.case_id,
        case_name=case.name,
        mrz_matched=request.mrz_matched,
        note=note,
        lines=lines,
    )


@traced(
    arguments=("request.mrz_matched",),
    identifying=("request.case",),
    result=lambda r: {"recorded": r.recorded},
)
async def apply_passport_verification(
    *,
    upstream: Upstream,
    web_app: WebApp,
    request: PassportVerificationRequest,
    plan: PassportVerificationPlan,
    actor: str,
    locks: CaseLocks,
) -> PassportVerification:
    """Save an already approved comparison, after reading the case once more. A case id that now
    maps to another case changes the plan, so it is refused too. The case stays locked from that
    read to the write, and a second approval on it is refused.
    """
    refusal = PassportError(
        "Another decision on this case is being saved. Review the case and request fresh approval."
    )
    async with locks.hold(plan.case_system_id, refuse=refusal) as lease:
        return await _apply_passport_verification(
            upstream=upstream, web_app=web_app, request=request, plan=plan, actor=actor, lease=lease
        )


async def _apply_passport_verification(
    *,
    upstream: Upstream,
    web_app: WebApp,
    request: PassportVerificationRequest,
    plan: PassportVerificationPlan,
    actor: str,
    lease: CaseLease,
) -> PassportVerification:
    current = await prepare_passport_verification(upstream=upstream, request=request, actor=actor)
    if current != plan:
        raise PassportError(
            "Case or passport results changed during approval. Review and request fresh approval."
        )
    await lease.ensure_held()
    await upstream.call(
        MRZ_DATA_VALIDATION,
        MrzDataValidationRequest(
            path=MrzDataValidationPath(case_system_id=plan.case_system_id),
            body=MRZResolutionRequestInput(mrz_matched=plan.mrz_matched, note=plan.note),
        ),
    )
    return PassportVerification(
        recorded=True,
        case_system_id=plan.case_system_id,
        url=web_app.case_page(plan.case_system_id),
        mrz_matched=plan.mrz_matched,
        note=plan.note,
        guidance=_GUIDANCE,
    )
