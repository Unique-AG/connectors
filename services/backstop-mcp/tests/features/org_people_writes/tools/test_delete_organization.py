"""`delete_organization`: format a confirmation prompt, then delete only once it is confirmed."""

import logging
from collections.abc import AsyncGenerator

import httpx
import pytest
import respx
from fastmcp.exceptions import ToolError
from mcp_elicitation import NotConfirmedError
from pydantic import TypeAdapter

from backstop_mcp.backstop_client import BackstopClient
from backstop_mcp.dependencies import get_elicitation
from backstop_mcp.features.org_people_writes import (
    DeletedOrganizationResponse,
    DeleteOrganizationInput,
    DeletePartyWithLocationsCommand,
    get_delete_party_with_locations_command_factory,
    get_modify_contact_location_command_factory,
)
from backstop_mcp.features.org_people_writes.tools.delete_organization import delete_organization
from backstop_mcp.server.tools import TOOLS
from tests.features.party_resolver.helpers import (
    ctx_cancel,
    ctx_confirm,
    ctx_decline,
    ctx_keep,
    ctx_no_elicitation_capability,
    ctx_skip_confirmation,
    make_resolve_party_query,
)
from tests.helpers import BASE_URL, client_factory, credential
from tests.server.tools.helpers import tool_model

_ORGANIZATION: TypeAdapter[DeleteOrganizationInput] = TypeAdapter(DeleteOrganizationInput)
_ID = "org-1"
_NAME = "Acme Advisors"
_LOC_1 = "loc-1"


@pytest.fixture
async def client() -> AsyncGenerator[BackstopClient]:
    factory = client_factory()
    yield factory.for_credential(credential())
    await factory.aclose()


def make_command(client: BackstopClient) -> DeletePartyWithLocationsCommand:
    return get_delete_party_with_locations_command_factory(
        client,
        modify_contact_location_command=get_modify_contact_location_command_factory(client),
    )


def _organization_document(*, location_ids: tuple[str, ...] = (_LOC_1,)) -> dict[str, object]:
    return {
        "data": {
            "id": _ID,
            "type": "organizations",
            "attributes": {"name": _NAME},
            "relationships": {
                "contactLocations": {
                    "data": [{"type": "contact-locations", "id": loc_id} for loc_id in location_ids]
                }
            },
        },
        "included": [
            {
                "type": "contact-locations",
                "id": loc_id,
                "attributes": {"locationTitle": f"HQ {loc_id}"},
            }
            for loc_id in location_ids
        ],
    }


def _mock_cascade() -> tuple[respx.Route, respx.Route, respx.Route]:
    preview = respx.get(f"{BASE_URL}/organizations/{_ID}").mock(
        return_value=httpx.Response(200, json=_organization_document())
    )
    location = respx.delete(f"{BASE_URL}/contact-locations/{_LOC_1}").mock(
        return_value=httpx.Response(204)
    )
    party = respx.delete(f"{BASE_URL}/organizations/{_ID}").mock(return_value=httpx.Response(204))
    return preview, location, party


class TestDeleteOrganization:
    def test_is_registered(self) -> None:
        assert delete_organization in TOOLS

    @respx.mock
    async def test_refuses_when_the_client_cannot_ask(self, client: BackstopClient) -> None:
        _preview, location, party = _mock_cascade()

        with pytest.raises(NotConfirmedError) as raised:
            await delete_organization(
                ctx_no_elicitation_capability(),
                organization=_ORGANIZATION.validate_python(
                    {"search_type": "organizations", "party_id": _ID}
                ),
                resolve_party_query=make_resolve_party_query(client),
                delete_party_with_locations_command=make_command(client),
                elicitation=get_elicitation(),
            )

        assert raised.value.result.reason == "unavailable"
        assert str(raised.value).startswith("The organization was not deleted.")
        assert location.call_count == 0
        assert party.call_count == 0

    @respx.mock
    async def test_deletes_without_asking_when_the_call_skips_confirmation(
        self, client: BackstopClient
    ) -> None:
        _preview, _location, party = _mock_cascade()

        result = tool_model(
            await delete_organization(
                ctx_skip_confirmation(),
                organization=_ORGANIZATION.validate_python(
                    {"search_type": "organizations", "party_id": _ID}
                ),
                resolve_party_query=make_resolve_party_query(client),
                delete_party_with_locations_command=make_command(client),
                elicitation=get_elicitation(),
            ),
            DeletedOrganizationResponse,
        )

        assert result.id == _ID
        assert party.call_count == 1

    @respx.mock
    async def test_reads_the_organization_and_shows_it_before_deleting(
        self, client: BackstopClient
    ) -> None:
        preview, location, party = _mock_cascade()
        prompts: list[str] = []

        result = tool_model(
            await delete_organization(
                ctx_confirm(prompts),
                organization=_ORGANIZATION.validate_python(
                    {"search_type": "organizations", "party_id": _ID}
                ),
                resolve_party_query=make_resolve_party_query(client),
                delete_party_with_locations_command=make_command(client),
                elicitation=get_elicitation(),
            ),
            DeletedOrganizationResponse,
        )

        assert result.id == _ID
        assert len(prompts) == 1
        assert _NAME in prompts[0]
        assert "1" in prompts[0]
        assert "contact location" in prompts[0]
        assert preview.call_count == 2
        assert location.call_count == 1
        assert party.call_count == 1

    @respx.mock
    async def test_keeping_the_record_does_not_write(self, client: BackstopClient) -> None:
        preview, location, party = _mock_cascade()

        with pytest.raises(ToolError, match="not confirmed"):
            await delete_organization(
                ctx_keep(),
                organization=_ORGANIZATION.validate_python(
                    {"search_type": "organizations", "party_id": _ID}
                ),
                resolve_party_query=make_resolve_party_query(client),
                delete_party_with_locations_command=make_command(client),
                elicitation=get_elicitation(),
            )

        assert preview.call_count == 1
        assert location.call_count == 0
        assert party.call_count == 0

    @respx.mock
    async def test_cancelled_elicitation_does_not_write(self, client: BackstopClient) -> None:
        _preview, location, party = _mock_cascade()

        with pytest.raises(ToolError, match="not confirmed"):
            await delete_organization(
                ctx_cancel(),
                organization=_ORGANIZATION.validate_python(
                    {"search_type": "organizations", "party_id": _ID}
                ),
                resolve_party_query=make_resolve_party_query(client),
                delete_party_with_locations_command=make_command(client),
                elicitation=get_elicitation(),
            )

        assert location.call_count == 0
        assert party.call_count == 0

    @respx.mock
    async def test_a_successful_delete_logs_a_warning(
        self, client: BackstopClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        _mock_cascade()

        with caplog.at_level(logging.INFO):
            await delete_organization(
                ctx_confirm(),
                organization=_ORGANIZATION.validate_python(
                    {"search_type": "organizations", "party_id": _ID}
                ),
                resolve_party_query=make_resolve_party_query(client),
                delete_party_with_locations_command=make_command(client),
                elicitation=get_elicitation(),
            )

        [record] = [r for r in caplog.records if r.getMessage() == "Deleted party"]
        assert record.levelno == logging.WARNING

    @respx.mock
    async def test_a_declined_delete_logs_the_refusal(
        self, client: BackstopClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        _mock_cascade()

        with caplog.at_level(logging.INFO), pytest.raises(ToolError):
            await delete_organization(
                ctx_decline(),
                organization=_ORGANIZATION.validate_python(
                    {"search_type": "organizations", "party_id": _ID}
                ),
                resolve_party_query=make_resolve_party_query(client),
                delete_party_with_locations_command=make_command(client),
                elicitation=get_elicitation(),
            )

        [record] = [r for r in caplog.records if r.getMessage() == "Confirmation not given"]
        assert record.levelno == logging.INFO
        assert record.__dict__["reason"] == "declined"
        assert [r for r in caplog.records if r.getMessage() == "Deleted party"] == []

    @respx.mock
    async def test_confirmed_elicitation_deletes(self, client: BackstopClient) -> None:
        _preview, _location, party = _mock_cascade()

        result = tool_model(
            await delete_organization(
                ctx_confirm(),
                organization=_ORGANIZATION.validate_python(
                    {"search_type": "organizations", "party_id": _ID}
                ),
                resolve_party_query=make_resolve_party_query(client),
                delete_party_with_locations_command=make_command(client),
                elicitation=get_elicitation(),
            ),
            DeletedOrganizationResponse,
        )

        assert result.id == _ID
        assert party.call_count == 1

    @respx.mock
    async def test_declined_elicitation_does_not_write(self, client: BackstopClient) -> None:
        _preview, location, party = _mock_cascade()

        with pytest.raises(ToolError, match="not confirmed") as raised:
            await delete_organization(
                ctx_decline(),
                organization=_ORGANIZATION.validate_python(
                    {"search_type": "organizations", "party_id": _ID}
                ),
                resolve_party_query=make_resolve_party_query(client),
                delete_party_with_locations_command=make_command(client),
                elicitation=get_elicitation(),
            )

        assert str(raised.value).startswith("The organization was not deleted.")
        assert location.call_count == 0
        assert party.call_count == 0
