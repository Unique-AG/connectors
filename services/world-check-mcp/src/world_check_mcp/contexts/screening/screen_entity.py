from datetime import date

from mcp_observability import traced

from world_check_mcp.contexts.cases import CaseNotFoundError
from world_check_mcp.contexts.cases import get_case_reference
from world_check_mcp.contexts.screening.case_id import derived_case_id
from world_check_mcp.contexts.screening.case_id import field_parts
from world_check_mcp.contexts.screening.errors import ScreeningError
from world_check_mcp.contexts.screening.fields import check_entity
from world_check_mcp.contexts.screening.fields import screening_arguments
from world_check_mcp.contexts.screening.models import EntityType
from world_check_mcp.contexts.screening.models import FieldValue
from world_check_mcp.contexts.screening.models import Gender
from world_check_mcp.contexts.screening.models import ScreeningOutcome
from world_check_mcp.contexts.screening.outcome import outcome
from world_check_mcp.upstream import GET_CASE_TEMPLATE_FOR_GROUP
from world_check_mcp.upstream import GET_COUNTRIES
from world_check_mcp.upstream import GET_NATIONALITIES
from world_check_mcp.upstream import GetCaseTemplateForGroupPath
from world_check_mcp.upstream import GetCaseTemplateForGroupRequest
from world_check_mcp.upstream import GetCountriesRequest
from world_check_mcp.upstream import GetNationalitiesRequest
from world_check_mcp.upstream import SAVE_AND_SCREEN
from world_check_mcp.upstream import Upstream
from world_check_mcp.upstream import WebApp


@traced(
    arguments=("entity_type", "group_id", "limit"),
    result=lambda r: {"matches_returned": r.matches_returned},
)
async def screen_entity(
    *,
    upstream: Upstream,
    web_app: WebApp,
    name: str,
    entity_type: EntityType,
    group_id: str,
    case_id: str | None = None,
    dob: date | None = None,
    nationality: str | None = None,
    country_of_residence: str | None = None,
    place_of_birth: str | None = None,
    registered_country: str | None = None,
    gender: Gender | None = None,
    secondary_fields: list[FieldValue] | None = None,
    custom_fields: list[FieldValue] | None = None,
    limit: int = 20,
) -> ScreeningOutcome:
    """Create a WATCHLIST case and screen it synchronously."""
    check_entity(
        entity_type=entity_type,
        dob=dob,
        nationality=nationality,
        country_of_residence=country_of_residence,
        place_of_birth=place_of_birth,
        registered_country=registered_country,
        gender=gender,
        case_id=case_id,
    )
    effective_case_id = case_id or derived_case_id(
        "WATCHLIST",
        group_id,
        entity_type,
        name,
        dob,
        nationality,
        country_of_residence,
        place_of_birth,
        registered_country,
        gender,
        *field_parts(fields=secondary_fields),
        *field_parts(fields=custom_fields),
    )
    await refuse_existing_case(
        upstream=upstream, case_id=effective_case_id, chosen=case_id is not None
    )
    template = await upstream.call(
        GET_CASE_TEMPLATE_FOR_GROUP,
        GetCaseTemplateForGroupRequest(path=GetCaseTemplateForGroupPath(group_id=group_id)),
    )
    countries = await upstream.call(GET_COUNTRIES, GetCountriesRequest())
    nationalities = await upstream.call(GET_NATIONALITIES, GetNationalitiesRequest())
    saved = await upstream.call_untyped(
        SAVE_AND_SCREEN,
        **screening_arguments(
            name=name,
            entity_type=entity_type,
            group_id=group_id,
            template=template,
            countries=countries.root,
            nationalities=nationalities.root,
            case_id=effective_case_id,
            dob=dob,
            nationality=nationality,
            country_of_residence=country_of_residence,
            place_of_birth=place_of_birth,
            registered_country=registered_country,
            gender=gender,
            secondary_fields=list(secondary_fields or []),
            custom_fields=list(custom_fields or []),
        ),
    )
    return outcome(screened=saved, web_app=web_app, limit=limit)


async def refuse_existing_case(
    *, upstream: Upstream, case_id: str | None, chosen: bool = True
) -> None:
    if case_id is None:
        return
    try:
        existing = await get_case_reference(upstream=upstream, case_id=case_id)
    except CaseNotFoundError:
        return
    if chosen:
        raise ScreeningError(
            f"case_id already exists (case_system_id={existing.case_system_id}). "
            "Use get_case or rescreen_case."
        )
    raise ScreeningError(
        f"These details were already screened (case_system_id={existing.case_system_id}). "
        "Use rescreen_case to screen it again, or pass your own case_id to screen a "
        "different entity with the same details."
    )
