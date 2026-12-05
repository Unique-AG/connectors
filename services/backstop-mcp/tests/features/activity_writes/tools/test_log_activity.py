"""`log_activity`: party resolve then the matching create command."""

from collections.abc import AsyncGenerator
from inspect import signature

import httpx
import pytest
import respx
from pydantic import TypeAdapter

from backstop_mcp.backstop_client import BackstopClient
from backstop_mcp.features.activity_writes import (
    LogActivityCommand,
    LogActivityInput,
    LoggedActivityResponse,
    get_log_activity_command_factory,
    get_log_meeting_or_call_command_factory,
    get_log_note_command_factory,
    get_log_task_command_factory,
)
from backstop_mcp.features.activity_writes.tools.log_activity import log_activity
from backstop_mcp.features.party_resolver import PartyAmbiguousResponse, PartyCandidateResponse
from backstop_mcp.features.resolution import NotFoundResponse
from backstop_mcp.features.system_users import SystemUserDto
from backstop_mcp.features.ui_links import BuildEntityLinkUtil
from backstop_mcp.server.tools import TOOLS
from tests.features.party_resolver.helpers import make_resolve_party_query
from tests.helpers import (
    BASE_URL,
    client_factory,
    collection,
    credential,
    recorded_json_bodies,
    resource,
    system_users_service,
    time_zones_service,
)
from tests.server.tools.helpers import object_dict, tool_model, tool_model_union

_ACTIVITY: TypeAdapter[LogActivityInput] = TypeAdapter(LogActivityInput)
_PARTY_ID = "27871657"
_NOTE_ID = "76280387"
_CALLER = SystemUserDto(id="su-author", user_name="bob.smith", name="Bob Smith")


@pytest.fixture
async def client() -> AsyncGenerator[BackstopClient]:
    factory = client_factory()
    yield factory.for_credential(credential())
    await factory.aclose()


def make_command(client: BackstopClient) -> LogActivityCommand:
    return get_log_activity_command_factory(
        log_note_command=get_log_note_command_factory(
            client, build_entity_link_util=BuildEntityLinkUtil(ui_base_url=None)
        ),
        log_meeting_or_call_command=get_log_meeting_or_call_command_factory(
            client,
            time_zones_service=time_zones_service(client),
            build_entity_link_util=BuildEntityLinkUtil(ui_base_url=None),
        ),
        log_task_command=get_log_task_command_factory(
            client,
            system_users_service=system_users_service(client),
            build_entity_link_util=BuildEntityLinkUtil(ui_base_url=None),
        ),
    )


def _created(resource_type: str, resource_id: str, **attrs: object) -> httpx.Response:
    return httpx.Response(
        201,
        json={"data": {"id": resource_id, "type": resource_type, "attributes": attrs}},
    )


class TestLogActivity:
    def test_is_registered(self) -> None:
        assert log_activity in TOOLS

    def test_author_is_not_a_tool_parameter(self) -> None:
        assert "author" not in signature(log_activity).parameters

    @respx.mock
    async def test_resolves_the_party_then_posts_the_note(self, client: BackstopClient) -> None:
        route = respx.post(f"{BASE_URL}/notes").mock(
            return_value=_created("notes", _NOTE_ID, title="Follow up")
        )

        result = tool_model_union(
            await log_activity(
                activity=_ACTIVITY.validate_python(
                    {
                        "kind": "note",
                        "search_type": "people",
                        "party_id": _PARTY_ID,
                        "title": "Follow up",
                    }
                ),
                resolve_party_query=make_resolve_party_query(client),
                log_activity_command=make_command(client),
                caller=_CALLER,
            ),
            LoggedActivityResponse,
        )

        dumped = result.model_dump()
        assert dumped["id"] == _NOTE_ID
        assert dumped["kind"] == "note"
        assert route.call_count == 1
        data = object_dict(recorded_json_bodies(route)[0]["data"])
        attributes = object_dict(data["attributes"])
        relationships = object_dict(data["relationships"])
        assert relationships["author"] == {"data": {"type": "system-users", "id": _CALLER.id}}
        assert object_dict(attributes["attachedTo"])["resourceId"] == _PARTY_ID

    @respx.mock
    async def test_an_unresolved_search_is_not_found(self, client: BackstopClient) -> None:
        respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(200, json=collection())
        )
        respx.get(f"{BASE_URL}/people").mock(return_value=httpx.Response(200, json=collection()))

        result = tool_model_union(
            await log_activity(
                activity=_ACTIVITY.validate_python(
                    {
                        "kind": "note",
                        "search_type": "people",
                        "search": "Nobody",
                        "title": "Follow up",
                    }
                ),
                resolve_party_query=make_resolve_party_query(client),
                log_activity_command=make_command(client),
                caller=_CALLER,
            ),
            LoggedActivityResponse | NotFoundResponse,
        )

        assert isinstance(result, NotFoundResponse)
        assert result.query == "Nobody"
        assert result.scope == "people"

    @respx.mock
    async def test_returns_every_match_without_writing_when_the_name_is_ambiguous(
        self, client: BackstopClient
    ) -> None:
        respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(
                200,
                json=collection(
                    resource("o1", "organizations", name="Northwind A"),
                    resource("o2", "organizations", name="Northwind B"),
                ),
            )
        )
        notes = respx.post(f"{BASE_URL}/notes")

        result = tool_model(
            await log_activity(
                activity=_ACTIVITY.validate_python(
                    {
                        "kind": "note",
                        "search_type": "organizations",
                        "search": "Northwind",
                        "title": "Follow up",
                    }
                ),
                resolve_party_query=make_resolve_party_query(client),
                log_activity_command=make_command(client),
                caller=_CALLER,
            ),
            PartyAmbiguousResponse,
        )

        assert result == PartyAmbiguousResponse(
            query="Northwind",
            scope="organizations",
            candidates=[
                PartyCandidateResponse(
                    key=f"organizations:{party_id}",
                    label=f"{name} (organization)",
                    id=party_id,
                    search_type="organizations",
                    name=name,
                )
                for party_id, name in (("o1", "Northwind A"), ("o2", "Northwind B"))
            ],
        )
        assert notes.call_count == 0
