from typing import cast

import httpx
import pytest
import respx

from backstop_mcp.backstop_client import BackstopClient
from backstop_mcp.dependencies import get_elicitation
from backstop_mcp.features.custom_fields import CustomFieldsService
from backstop_mcp.features.data_hygiene import (
    AsOfResponse,
    DepartureSignal,
    EmploymentLinkResponse,
)
from backstop_mcp.features.org_people import PersonResolvedResponse
from backstop_mcp.features.org_people.tools.get_person import get_person
from backstop_mcp.features.party_resolver import (
    PartyAmbiguousResponse,
    PartyCandidateResponse,
    ResolvedPartyResponse,
)
from backstop_mcp.features.ui_links import BuildEntityLinkUtil
from backstop_mcp.models import CoercedId
from tests.features.data_hygiene.helpers import (
    EMPLOYEE_TYPE,
    FORMER_TYPE,
    person_org,
    relationship_types,
)
from tests.features.org_people.conftest import make_get_person_query
from tests.features.party_resolver.helpers import (
    BASE_URL,
    collection,
    ctx_decline,
    ctx_never_elicit,
    make_resolve_party_query,
    resource,
)
from tests.helpers import build_employment_index_factory, custom_fields_service
from tests.server.tools.helpers import object_dict, object_list, tool_model, tool_payload

_INDEX = build_employment_index_factory()
_EMPTY_DEFINITIONS: dict[str, object] = {"data": [], "links": {"next": None}}
_NO_UI_LINKS = BuildEntityLinkUtil(ui_base_url=None)


@pytest.fixture(autouse=True)
def _empty_custom_field_definitions() -> None:
    respx.get(f"{BASE_URL}/custom-field-definitions").mock(
        return_value=httpx.Response(200, json=_EMPTY_DEFINITIONS)
    )


def _catalog(client: BackstopClient) -> CustomFieldsService:
    return custom_fields_service(client)


# The measured trio on one live person: two retired addresses from previous firms alongside the
# current one.
CONTACT_EMAILS: list[dict[str, object]] = [
    {
        "type": "contact-emails",
        "id": "e1",
        "attributes": {"sortOrder": 0, "retired": True, "email": "bbetten@macfound.org"},
    },
    {
        "type": "contact-emails",
        "id": "e2",
        "attributes": {"sortOrder": 0, "retired": True, "email": "ben@northwind.example"},
    },
    {
        "type": "contact-emails",
        "id": "e3",
        "attributes": {"sortOrder": 0, "retired": False, "email": "ada@contoso.example"},
    },
]


def _person_document(
    *type_ids: str,
    attributes: dict[str, object] | None = None,
    relationships: dict[str, object] | None = None,
    included: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """A person GET shaped like the real nested-include response.

    One relationship per type id, all pointing at the same organization, with each type's own
    resource side-loaded alongside them — which is where the type name comes from now.
    `relationships` / `included` add whatever a requested include would have side-loaded.
    """
    employment_links = [
        person_org(f"er{index}", type_id=type_id, source_id="p9")
        for index, type_id in enumerate(type_ids)
    ]
    types = relationship_types(*dict.fromkeys(type_ids))
    return {
        "data": {
            "type": "people",
            "id": "p9",
            "attributes": attributes
            or {
                "name": "Jane Doe",
                "modifiedTimestamp": "2023-01-01T00:00:00Z",
                "modifiedBy": "crm-admin",
            },
            "relationships": {
                "entityRelationships": {
                    "data": [
                        {"type": "entity-relationships", "id": item["id"]}
                        for item in employment_links
                    ]
                },
                **(relationships or {}),
            },
        },
        "included": [*employment_links, *types, *(included or [])],
    }


class TestGetPerson:
    @pytest.mark.asyncio
    @respx.mock
    async def test_resolved_person_carries_its_name_and_canonical_url_at_the_top(
        self, client: BackstopClient
    ) -> None:
        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(200, json=_person_document())
        )
        respx.get(f"{BASE_URL}/entity-relationship-types").mock(
            return_value=httpx.Response(200, json={"data": [], "links": {}})
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                search_type="people",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=BuildEntityLinkUtil(
                    ui_base_url="https://tenant.example.test"
                ),
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        payload = tool_payload(result)
        assert payload["name"] == "Jane Doe"
        assert payload["url"] == (
            "https://tenant.example.test/backstop/crm/ManagePerson.action?display=&party_id=p9"
        )

    @pytest.mark.asyncio
    @respx.mock
    async def test_unique_search_fetches_person_and_employment_links(
        self, client: BackstopClient
    ) -> None:

        respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(
                200,
                json=collection(resource("p9", "people", name="Jane Doe")),
            )
        )
        person_get = respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(200, json=_person_document(FORMER_TYPE))
        )
        types_get = respx.get(f"{BASE_URL}/entity-relationship-types").mock(
            return_value=httpx.Response(200, json={"data": [], "links": {}})
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                search="Jane Doe",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        assert result.resolved == ResolvedPartyResponse(
            id="p9", search_type="people", name="Jane Doe"
        )
        assert result.employments == [
            EmploymentLinkResponse(
                status="former",
                person_id="p9",
                person_type="people",
                organization_id="o1",
                organization_type="organizations",
                signal=DepartureSignal.FORMER_TYPE,
                end_date=None,
                relationship_type_id=FORMER_TYPE,
                relationship_type_name="is a former employee of",
            )
        ]
        assert result.as_of == AsOfResponse(
            modified_timestamp="2023-01-01T00:00:00Z", modified_by="crm-admin"
        )
        # The nested hop is what populates each relationship's own type linkage, and it has to
        # arrive on this one GET: without it the detector has no type id to classify.
        sent = str(person_get.calls.last.request.url).replace("%3D", "=").replace("%2C", ",")
        assert "include=entityRelationships,entityRelationships.entityRelationshipType" in sent
        assert types_get.call_count == 0

    @pytest.mark.asyncio
    @respx.mock
    async def test_publishes_is_key_employee(self, client: BackstopClient) -> None:
        respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(
                200,
                json=collection(resource("p9", "people", name="Jane Doe")),
            )
        )
        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200,
                json=_person_document(
                    attributes={"name": "Jane Doe", "isKeyEmployee": True},
                ),
            )
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                search="Jane Doe",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        assert result.person.is_key_employee is True
        dumped = object_dict(tool_payload(result)["person"])
        assert dumped["is_key_employee"] is True
        assert "isKeyEmployee" not in dumped

    @pytest.mark.asyncio
    @respx.mock
    async def test_undated_tie_at_the_same_org_breaks_toward_departed(
        self, client: BackstopClient
    ) -> None:
        """A person carrying both `is a former employee of` and `is employee of` against one
        organization, neither dated: `EmploymentIndex`'s winner-per-pair fold breaks an undated
        tie toward `FORMER` — under-reporting a departure is the costlier error."""

        respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(
                200,
                json=collection(resource("p9", "people", name="Jane Doe")),
            )
        )
        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(200, json=_person_document(FORMER_TYPE, EMPLOYEE_TYPE))
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                search="Jane Doe",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        assert len(result.employments) == 1
        assert result.employments[0].status == "former"
        assert result.employments[0].organization_id == "o1"

    @pytest.mark.asyncio
    @respx.mock
    async def test_fetches_resolved_collection_when_hit_is_not_people(
        self, client: BackstopClient
    ) -> None:
        """Name search uses shared PERSON_* types; a contact hit must GET /contacts/{id}."""

        respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(
                200,
                json=collection(resource("c9", "contacts", name="Jane Contact")),
            )
        )
        contact_get = respx.get(f"{BASE_URL}/contacts/c9").mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "type": "contacts",
                        "id": "c9",
                        "attributes": {"name": "Jane Contact"},
                        "relationships": {"entityRelationships": {"data": []}},
                    },
                    "included": [],
                },
            )
        )
        people_get = respx.get(url__regex=rf"{BASE_URL}/people/\w+").mock(
            return_value=httpx.Response(200, json={})
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                search="Jane Contact",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        assert result.resolved == ResolvedPartyResponse(
            id="c9", search_type="contacts", name="Jane Contact"
        )
        assert contact_get.call_count == 1
        assert people_get.call_count == 0

    @pytest.mark.asyncio
    @respx.mock
    async def test_trusted_contact_party_id_fetches_contacts_collection(
        self, client: BackstopClient
    ) -> None:

        contact_get = respx.get(f"{BASE_URL}/contacts/c9").mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "type": "contacts",
                        "id": "c9",
                        "attributes": {"name": "Jane Contact"},
                        "relationships": {"entityRelationships": {"data": []}},
                    },
                    "included": [],
                },
            )
        )
        people_get = respx.get(url__regex=rf"{BASE_URL}/people/\w+").mock(
            return_value=httpx.Response(200, json={})
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                party_id="c9",
                search_type="contacts",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        assert result.resolved == ResolvedPartyResponse(
            id="c9", search_type="contacts", name="Jane Contact"
        )
        assert contact_get.call_count == 1
        assert people_get.call_count == 0

    @pytest.mark.asyncio
    @respx.mock
    async def test_ambiguous_search_skips_person_get(self, client: BackstopClient) -> None:

        respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(
                200,
                json=collection(
                    resource("p1", "people", name="Jane A"),
                    resource("p2", "people", name="Jane B"),
                ),
            )
        )
        person_get = respx.get(url__regex=rf"{BASE_URL}/people/\w+").mock(
            return_value=httpx.Response(200, json={})
        )

        result = tool_model(
            await get_person(
                ctx_decline(),
                search="Jane",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PartyAmbiguousResponse,
        )

        assert result == PartyAmbiguousResponse(
            query="Jane",
            scope="people",
            candidates=[
                PartyCandidateResponse(
                    key="people:p1",
                    label="Jane A (person)",
                    id="p1",
                    search_type="people",
                    name="Jane A",
                ),
                PartyCandidateResponse(
                    key="people:p2",
                    label="Jane B (person)",
                    id="p2",
                    search_type="people",
                    name="Jane B",
                ),
            ],
        )
        assert person_get.call_count == 0

    def test_docstring_instructs_model_to_relay_employments(self) -> None:
        doc = get_person.__doc__ or ""
        assert "employments" in doc
        assert "relay" in doc.lower()

    @pytest.mark.asyncio
    @respx.mock
    async def test_does_not_declare_glossary_meta(self, client: BackstopClient) -> None:

        respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(
                200,
                json=collection(resource("p9", "people", name="Jane Doe")),
            )
        )
        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(200, json=_person_document(FORMER_TYPE))
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                search="Jane Doe",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        assert "glossary_meta" not in PersonResolvedResponse.model_fields
        assert "glossary_meta" not in result.model_dump()
        assert "glossary_meta" not in (get_person.__doc__ or "")


class TestGetPersonIncludes:
    @pytest.mark.asyncio
    @respx.mock
    async def test_retired_addresses_arrive_flagged_beside_the_live_one(
        self, client: BackstopClient
    ) -> None:

        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200,
                json=_person_document(
                    FORMER_TYPE,
                    relationships={
                        "contactEmails": {
                            "data": [
                                {"type": "contact-emails", "id": email["id"]}
                                for email in CONTACT_EMAILS
                            ]
                        }
                    },
                    included=CONTACT_EMAILS,
                ),
            )
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                include=["email_addresses"],
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        included = result.included
        assert included is not None
        assert included.email_addresses is not None
        assert [(email.email, email.retired) for email in included.email_addresses] == [
            ("bbetten@macfound.org", True),
            ("ben@northwind.example", True),
            ("ada@contoso.example", False),
        ]

    @pytest.mark.asyncio
    @respx.mock
    async def test_requested_includes_ride_along_with_the_employment_side_load(
        self, client: BackstopClient
    ) -> None:
        """One GET carries both, and the empty plan must not leave a comma behind."""

        person_get = respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200,
                json=_person_document(
                    FORMER_TYPE,
                    relationships={
                        "contactEmails": {"data": [{"type": "contact-emails", "id": "e3"}]},
                        "company": {"data": {"type": "organizations", "id": "o1"}},
                    },
                    included=[
                        CONTACT_EMAILS[2],
                        {
                            "type": "organizations",
                            "id": "o1",
                            "attributes": {
                                "name": "Contoso Pension",
                                "legalName": "Contoso Pension, LLC",
                                "website": "www.contoso.example",
                                "city": "Scottsdale",
                                "state": "AZ",
                                "country": "United States of America",
                            },
                        },
                    ],
                ),
            )
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                include=["email_addresses", "company"],
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        assert person_get.calls.last.request.url.params["include"] == (
            "entityRelationships,entityRelationships.entityRelationshipType,contactEmails,company"
        )
        included = result.included
        assert included is not None
        assert included.company is not None
        assert included.company.name == "Contoso Pension"
        # The employment index reads the same document; asking for includes does not disturb it.
        assert [link.status for link in result.employments] == ["former"]
        assert result.employments[0].organization_id == "o1"

    @pytest.mark.asyncio
    @respx.mock
    async def test_omitting_include_leaves_no_included_key_and_no_trailing_comma(
        self, client: BackstopClient
    ) -> None:

        person_get = respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(200, json=_person_document(EMPLOYEE_TYPE))
        )

        payload = tool_payload(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            )
        )

        assert "included" not in payload
        assert person_get.calls.last.request.url.params["include"] == (
            "entityRelationships,entityRelationships.entityRelationshipType"
        )

    @pytest.mark.asyncio
    @respx.mock
    async def test_the_person_tool_wires_locations_and_the_representative_too(
        self, client: BackstopClient
    ) -> None:
        """The person table maps the same two relationship names the organization table does."""

        person_get = respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200,
                json=_person_document(
                    EMPLOYEE_TYPE,
                    relationships={
                        "contactLocations": {
                            "data": [{"type": "contact-locations", "id": "loc-1"}]
                        },
                        "representative": {"data": {"type": "system-users", "id": "u1"}},
                    },
                    included=[
                        {
                            "type": "contact-locations",
                            "id": "loc-1",
                            "attributes": {
                                "locationTitle": "Business",
                                "address": "1 Contoso Way",
                                "city": "Scottsdale",
                                "state": "AZ",
                                "country": "United States of America",
                                "postalCode": "85255",
                                "phoneNumber": "(555) 010-0000",
                                "isPrimaryLocation": True,
                            },
                        },
                        {
                            "type": "system-users",
                            "id": "u1",
                            "attributes": {
                                "name": "Margaret Lucas",
                                "userName": "mlucas",
                                "email": "margaret.lucas@example.com",
                                "phoneNumber": "12122321462",
                            },
                        },
                    ],
                ),
            )
        )

        result = tool_model(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                include=["locations", "representative"],
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            ),
            PersonResolvedResponse,
        )

        assert person_get.calls.last.request.url.params["include"] == (
            "entityRelationships,entityRelationships.entityRelationshipType,"
            "contactLocations,representative"
        )
        included = result.included
        assert included is not None
        assert included.locations is not None
        assert [one.location_title for one in included.locations] == ["Business"]
        assert included.representative is not None
        assert included.representative.user_name == "mlucas"


class TestGetPersonOmitsNullsFromTheWire:
    """The payload carries no nulls at all: an absent key means "no value", not "we did not look".

    Asserted on the raw payload, because `tool_model` reads absent and null identically and would
    not notice this behaviour changing in either direction.
    """

    @pytest.mark.asyncio
    @respx.mock
    async def test_a_null_backstop_attribute_is_not_a_key_but_a_filled_one_is(
        self, client: BackstopClient
    ) -> None:

        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200,
                json=_person_document(
                    EMPLOYEE_TYPE,
                    attributes={
                        "name": "Jane Doe",
                        "jobTitle": None,
                        "modifiedTimestamp": "2023-01-01T00:00:00Z",
                        "modifiedBy": "crm-admin",
                    },
                ),
            )
        )

        payload = tool_payload(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            )
        )

        person = object_dict(payload["person"])
        assert "jobTitle" not in person
        assert "job_title" not in person
        assert person["name"] == "Jane Doe"

    @pytest.mark.asyncio
    @respx.mock
    async def test_top_level_attributes_are_published_as_snake_case(
        self, client: BackstopClient
    ) -> None:
        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200,
                json=_person_document(
                    EMPLOYEE_TYPE,
                    attributes={
                        "name": "Jane Doe",
                        "firstName": "Jane",
                        "lastName": "Doe",
                        "jobTitle": "Managing Director",
                        "email": "jane@example.com",
                        "isEmployee": False,
                        "isKeyEmployee": True,
                        "department": "",
                        "modifiedTimestamp": "2023-01-01T00:00:00Z",
                        "modifiedBy": "crm-admin",
                    },
                ),
            )
        )

        payload = tool_payload(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            )
        )

        person = object_dict(payload["person"])
        assert person["first_name"] == "Jane"
        assert person["last_name"] == "Doe"
        assert person["job_title"] == "Managing Director"
        assert person["email"] == "jane@example.com"
        assert person["is_employee"] is False
        assert person["is_key_employee"] is True
        assert "department" not in person
        assert "firstName" not in person
        assert "jobTitle" not in person
        assert "isKeyEmployee" not in person

    @pytest.mark.asyncio
    @respx.mock
    async def test_raw_custom_field_dump_is_absent_from_the_record(
        self, client: BackstopClient
    ) -> None:

        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200,
                json=_person_document(
                    EMPLOYEE_TYPE,
                    attributes={
                        "name": "Jane Doe",
                        "regularCustomFieldValues": [
                            {"definitionId": 202, "name": "Party Field", "value": "party-value"}
                        ],
                        "modifiedTimestamp": "2023-01-01T00:00:00Z",
                        "modifiedBy": "crm-admin",
                    },
                ),
            )
        )

        payload = tool_payload(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            )
        )

        person = object_dict(payload["person"])
        assert "regularCustomFieldValues" not in person
        assert "regular_custom_field_values" not in person
        assert object_list(payload["custom_field_values"]) == []

    @pytest.mark.asyncio
    @respx.mock
    async def test_as_of_is_absent_when_backstop_records_no_provenance(
        self, client: BackstopClient
    ) -> None:

        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200, json=_person_document(EMPLOYEE_TYPE, attributes={"name": "Jane Doe"})
            )
        )

        payload = tool_payload(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            )
        )

        assert "as_of" not in payload

    @pytest.mark.asyncio
    @respx.mock
    async def test_resolved_omits_name_when_the_record_has_none(
        self, client: BackstopClient
    ) -> None:

        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200,
                json=_person_document(
                    EMPLOYEE_TYPE,
                    attributes={
                        "modifiedTimestamp": "2023-01-01T00:00:00Z",
                        "modifiedBy": "crm-admin",
                    },
                ),
            )
        )

        payload = tool_payload(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            )
        )

        resolved = object_dict(payload["resolved"])
        assert resolved["id"] == "p9"
        assert "name" not in resolved


class TestGetPersonCustomFields:
    @pytest.mark.asyncio
    @respx.mock
    async def test_party_bean_value_resolves_without_a_person_bean_definition(
        self, client: BackstopClient
    ) -> None:
        respx.get(f"{BASE_URL}/custom-field-definitions").mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": [
                        resource(
                            "202",
                            "custom-field-definitions",
                            name="Party Field",
                            entityType="PartyBean",
                            fieldType="text",
                            tabName="Party Tab",
                            groupName="Party Group",
                            groupId=22,
                            layoutName="Party Layout",
                        )
                    ],
                    "links": {"next": None},
                },
            )
        )
        respx.get(f"{BASE_URL}/people/p9").mock(
            return_value=httpx.Response(
                200,
                json=_person_document(
                    EMPLOYEE_TYPE,
                    attributes={
                        "name": "Jane Doe",
                        "regularCustomFieldValues": [
                            {"definitionId": 202, "name": "Party Field", "value": "party-value"}
                        ],
                        "modifiedTimestamp": "2023-01-01T00:00:00Z",
                        "modifiedBy": "crm-admin",
                    },
                ),
            )
        )

        payload = tool_payload(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            )
        )

        values = [object_dict(item) for item in object_list(payload["custom_field_values"])]
        assert values == [
            {
                "definition_id": "202",
                "name": "Party Field",
                "layout_name": "Party Layout",
                "group_name": "Party Group",
                "field_type": "text",
                "tab_name": "Party Tab",
                "group_id": 22,
                "entity_type": "PartyBean",
                "value": "party-value",
            }
        ]
        assert "regularCustomFieldValues" not in object_dict(payload["person"])

        filtered = tool_payload(
            await get_person(
                ctx_never_elicit(),
                party_id="p9",
                custom_field_definition_ids=cast(list[CoercedId], [202]),
                resolve_party_query=make_resolve_party_query(client),
                get_person_query=make_get_person_query(
                    client, custom_fields=_catalog(client), employment_index_factory=_INDEX
                ),
                build_entity_link_util=_NO_UI_LINKS,
                elicitation=get_elicitation(),
            )
        )
        assert [
            object_dict(item)["definition_id"]
            for item in object_list(filtered["custom_field_values"])
        ] == ["202"]
