from collections.abc import Sequence
from typing import Annotated, Literal

from fastmcp import Context
from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp.types import InputRequiredResult, ToolAnnotations
from mcp_elicitation import Elicitation, needs_answer
from mcp_observability import trace_arguments
from pydantic import Field

from backstop_mcp.dependencies import get_elicitation
from backstop_mcp.features.custom_fields import CustomFieldFilters
from backstop_mcp.features.data_hygiene import AsOfResponse
from backstop_mcp.features.includes import PersonInclude
from backstop_mcp.features.org_people import GetPersonQuery, PersonResolvedResponse
from backstop_mcp.features.org_people.dependencies import get_person_query_factory
from backstop_mcp.features.party_resolver import (
    PARTY_ID_DEFAULT_SEARCH_TYPE_DESCRIPTION,
    SEARCH_DEFAULT_SEARCH_TYPE_DESCRIPTION,
    PartyAmbiguousResponse,
    ResolvedPartyResponse,
    ResolvePartyQuery,
    get_resolve_party_query_factory,
    unresolved_party_response,
)
from backstop_mcp.features.resolution import (
    NotFoundResponse,
    Resolved,
    elicit_if_ambiguous,
)
from backstop_mcp.features.ui_links import (
    BuildEntityLinkUtil,
    PersonLinkTarget,
    get_build_entity_link_util_factory,
)
from backstop_mcp.models import CoercedId, coerce_ids, published_output_schema

type GetPersonResponse = PartyAmbiguousResponse | NotFoundResponse | PersonResolvedResponse


@tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
    output_schema=published_output_schema(GetPersonResponse),
)
@trace_arguments("search_type", "party_id", "include", identifying=("search",))
async def get_person(
    ctx: Context,
    party_id: Annotated[
        str | None,
        Field(
            description=PARTY_ID_DEFAULT_SEARCH_TYPE_DESCRIPTION,
        ),
    ] = None,
    search: Annotated[
        str | None,
        Field(
            description=SEARCH_DEFAULT_SEARCH_TYPE_DESCRIPTION,
        ),
    ] = None,
    search_type: Annotated[
        Literal["people", "contacts", "employees"] | None,
        Field(
            description=(
                "Collection to resolve against. Echo `search_type` from a prior resolve "
                "when retrying with `party_id` — a contact or employee id is not a people "
                "id. Defaults to people."
            ),
        ),
    ] = None,
    include: Annotated[
        Sequence[PersonInclude],
        Field(
            description=(
                "snake_case only: locations, email_addresses, company, representative. "
                "`employments` and `categories` are always on the person; they are not include "
                "keys. Related records to side-load on the same request, returned under "
                "`included`: `locations` for the postal addresses on file with their "
                "per-address phone numbers; `email_addresses` for the person's address book, "
                "with retired addresses flagged rather than hidden; `company` for the "
                "organization they work at; `representative` for the colleague at our own "
                "firm who owns the relationship, which is not a way to contact the person. "
                "Omit to return only the person's own fields."
            ),
        ),
    ] = (),
    custom_field_tabs: Annotated[
        Sequence[str],
        Field(
            description=(
                "Layout tab names whose custom-field values to keep. Case-insensitive. "
                "Combined with other custom-field filters with AND. Omit to keep every tab."
            ),
        ),
    ] = (),
    custom_field_groups: Annotated[
        Sequence[str],
        Field(
            description=(
                "Layout group names whose custom-field values to keep. Case-insensitive. "
                "Combined with other custom-field filters with AND. Omit to keep every group."
            ),
        ),
    ] = (),
    custom_field_group_ids: Annotated[
        Sequence[int],
        Field(
            description=(
                "Layout group ids whose custom-field values to keep, as published on "
                "definitions and by list_custom_field_groups. Combined with other "
                "custom-field filters with AND. Omit to keep every group."
            ),
        ),
    ] = (),
    custom_field_definition_ids: Annotated[
        Sequence[CoercedId],
        Field(
            description=(
                "Custom-field definition ids whose values to keep, as published on "
                "list_custom_fields `id` and on `custom_field_values[].definition_id`. "
                "JSON numbers are accepted. Combined with other custom-field filters with "
                "AND. Omit to keep every definition."
            ),
        ),
    ] = (),
    custom_field_names: Annotated[
        Sequence[str],
        Field(
            description=(
                "Custom-field names whose values to keep. Case-insensitive. Duplicate names "
                "stay distinct because each value keeps its definition id. Combined with other "
                "custom-field filters with AND. Omit to keep every name."
            ),
        ),
    ] = (),
    resolve_party_query: ResolvePartyQuery = Depends(get_resolve_party_query_factory),
    get_person_query: GetPersonQuery = Depends(get_person_query_factory),
    build_entity_link_util: BuildEntityLinkUtil = Depends(get_build_entity_link_util_factory),
    elicitation: Elicitation = Depends(get_elicitation),
) -> GetPersonResponse | InputRequiredResult:
    """Fetch one Backstop person by trusted Party ID or by name/email search.

    Never invent or guess a party_id. Only pass a party_id that was previously returned
    by this server's resolve echo (`id` / `search_type` / `name`), and pass that echo's
    `search_type` too when it is not `people`. Otherwise pass `search` (person name or
    email) and let the server resolve it.
    Exactly one of party_id or search must be provided.

    Title, department, location, and email are `job_title`, `department`, the `locations`
    include, and `email`. Do not ask the user for standard field names such as `job_title`
    or `department`. get_people_for_party leaves department off; call this when the prompt
    asks for it.

    Call like: {"party_id": "<id from prior resolve echo>", "include": ["locations", "company"]}

    Side-loads entityRelationships and their relationship types on the same GET (no extra round
    trip). `employments` lists every current and former organization link — always relay those
    entries; do not present a person as a current contact at an organization whose link has
    `status="former"` unless they explicitly asked for historical contacts. `is_key_employee`
    is present but unreliable; `get_people_for_party` is the source.

    Pass `include` to side-load related records on that same GET — addresses, the email address
    book, their organization, the representative. They come back under `included`, where a
    requested list is `[]` when there is nothing on file; omit `include` and only the person's
    own fields are returned. `representative` is the colleague at our own firm who owns the
    relationship, not a way to contact the person.

    `as_of` is plain provenance (modifiedTimestamp / modifiedBy). Relay it; do not treat
    record age as a staleness verdict.

    Custom-field values are returned under `custom_field_values`, joined to the catalog
    (definition id, name, layout, group, type, and value). Fields may belong to the person
    or to the shared party catalog; this tool joins both. Pass optional `custom_field_tabs`,
    `custom_field_groups`, `custom_field_group_ids`, `custom_field_definition_ids`, or
    `custom_field_names` to slice that list — filters AND together, and name/tab/group
    matching is case-insensitive. Values that are not in a field's current option list are
    kept and flagged. ENTITY-typed values are a resolvable reference (id, resource type,
    optional link); when the resource is a party collection, `search_type` is included so
    it can be echoed into `get_person` or `get_organization`. Call `list_custom_fields`
    for the catalog itself.
    """
    result = await resolve_party_query.run(
        search_type=search_type if search_type is not None else "people",
        party_id=party_id,
        search=search,
    )
    result = await elicit_if_ambiguous(ctx, elicitation, result)
    if needs_answer(result):
        return result
    if not isinstance(result, Resolved):
        return unresolved_party_response(result)

    party = result.value
    person_query_result = await get_person_query.run(
        search_type=party.search_type,
        party_id=party.id,
        include=include,
        custom_fields_filters=CustomFieldFilters(
            tabs=tuple(custom_field_tabs),
            groups=tuple(custom_field_groups),
            group_ids=tuple(custom_field_group_ids),
            definition_ids=coerce_ids(custom_field_definition_ids),
            names=tuple(custom_field_names),
        ),
    )
    person = person_query_result.person
    resolved = ResolvedPartyResponse.from_party(
        party, attributes=person.model_dump(by_alias=True, exclude_none=True)
    )
    return PersonResolvedResponse(
        name=resolved.name,
        person=person,
        resolved=resolved,
        as_of=AsOfResponse.from_attributes(person),
        employments=person_query_result.employments,
        included=person_query_result.included,
        custom_field_values=person_query_result.custom_field_values,
        url=build_entity_link_util.canonical_url(target=PersonLinkTarget(party_id=party.id)),
    )
