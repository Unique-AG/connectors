"""`delete_activity`: format a confirmation prompt, then delete only once it is confirmed."""

from collections.abc import AsyncGenerator

import httpx
import pytest
import respx
from fastmcp.exceptions import ToolError
from mcp_elicitation import NotConfirmedError

from backstop_mcp.backstop_client import BackstopApiError, BackstopClient
from backstop_mcp.dependencies import get_elicitation
from backstop_mcp.features.activity_history import GetActivityDetailQuery, GetMeetingAttendeesQuery
from backstop_mcp.features.activity_writes import (
    DeleteActivityInput,
    DeletedActivityResponse,
    get_delete_activity_command_factory,
)
from backstop_mcp.features.activity_writes.tools.delete_activity import delete_activity
from backstop_mcp.features.ui_links import BuildEntityLinkUtil
from backstop_mcp.server.tools import TOOLS
from tests.features.party_resolver.helpers import (
    ctx_cancel,
    ctx_confirm,
    ctx_decline,
    ctx_keep,
    ctx_no_elicitation_capability,
    ctx_skip_confirmation,
    ctx_unsupported,
)
from tests.helpers import BASE_URL, client_factory, credential
from tests.server.tools.helpers import tool_model

_NOTE_ID = "76280387"
_EMAIL_ID = "77001122"


@pytest.fixture
async def client() -> AsyncGenerator[BackstopClient]:
    factory = client_factory()
    yield factory.for_credential(credential())
    await factory.aclose()


def _detail_query(client: BackstopClient) -> GetActivityDetailQuery:
    return GetActivityDetailQuery(
        client=client,
        build_entity_link_util=BuildEntityLinkUtil(ui_base_url=None),
        get_meeting_attendees_query=GetMeetingAttendeesQuery(client=client),
    )


def _detail_document(resource_id: str, **attributes: object) -> dict[str, object]:
    return {
        "data": {
            "type": "entity-activity-details",
            "id": resource_id,
            "attributes": attributes,
        }
    }


class TestDeleteActivity:
    def test_is_registered(self) -> None:
        assert delete_activity in TOOLS

    @respx.mock
    async def test_refuses_when_the_client_cannot_ask(self, client: BackstopClient) -> None:
        respx.get(f"{BASE_URL}/entity-activity-details/{_NOTE_ID}").mock(
            return_value=httpx.Response(
                200,
                json=_detail_document(_NOTE_ID, type="note", title="Follow up"),
            )
        )
        route = respx.delete(f"{BASE_URL}/notes/{_NOTE_ID}").mock(return_value=httpx.Response(204))

        with pytest.raises(NotConfirmedError) as raised:
            await delete_activity(
                ctx_no_elicitation_capability(),
                activity=DeleteActivityInput(kind="note", activity_id=_NOTE_ID),
                get_activity_detail_query=_detail_query(client),
                delete_activity_command=get_delete_activity_command_factory(client),
                elicitation=get_elicitation(),
            )

        assert raised.value.result.reason == "unavailable"
        assert str(raised.value).startswith("The note was not deleted.")
        assert route.call_count == 0

    @respx.mock
    async def test_deletes_without_asking_when_the_call_skips_confirmation(
        self, client: BackstopClient
    ) -> None:
        details = respx.get(f"{BASE_URL}/entity-activity-details/{_NOTE_ID}").mock(
            return_value=httpx.Response(
                200,
                json=_detail_document(_NOTE_ID, type="note", title="Follow up"),
            )
        )
        route = respx.delete(f"{BASE_URL}/notes/{_NOTE_ID}").mock(return_value=httpx.Response(204))

        result = tool_model(
            await delete_activity(
                ctx_skip_confirmation(),
                activity=DeleteActivityInput(kind="note", activity_id=_NOTE_ID),
                get_activity_detail_query=_detail_query(client),
                delete_activity_command=get_delete_activity_command_factory(client),
                elicitation=get_elicitation(),
            ),
            DeletedActivityResponse,
        )

        assert result.id == _NOTE_ID
        assert route.call_count == 1
        assert details.call_count == 0

    @respx.mock
    async def test_reads_the_activity_then_deletes_after_elicit_accept(
        self, client: BackstopClient
    ) -> None:
        details = respx.get(f"{BASE_URL}/entity-activity-details/{_NOTE_ID}").mock(
            return_value=httpx.Response(
                200,
                json=_detail_document(
                    _NOTE_ID,
                    type="note",
                    title="Follow-up note",
                    description="<p>Called about renewal.</p>",
                ),
            )
        )
        route = respx.delete(f"{BASE_URL}/notes/{_NOTE_ID}").mock(return_value=httpx.Response(204))
        prompts: list[str] = []

        result = tool_model(
            await delete_activity(
                ctx_confirm(prompts),
                activity=DeleteActivityInput(kind="note", activity_id=_NOTE_ID),
                get_activity_detail_query=_detail_query(client),
                delete_activity_command=get_delete_activity_command_factory(client),
                elicitation=get_elicitation(),
            ),
            DeletedActivityResponse,
        )

        assert result.id == _NOTE_ID
        assert details.call_count == 1
        assert route.call_count == 1
        assert len(prompts) == 1
        assert "Follow-up note" in prompts[0]
        assert "Called about renewal" in prompts[0]
        assert "no recycle bin" in prompts[0]

    @respx.mock
    async def test_elicit_decline_does_not_delete(self, client: BackstopClient) -> None:
        respx.get(f"{BASE_URL}/entity-activity-details/{_NOTE_ID}").mock(
            return_value=httpx.Response(
                200,
                json=_detail_document(_NOTE_ID, type="note", title="Follow-up note"),
            )
        )
        route = respx.delete(f"{BASE_URL}/notes/{_NOTE_ID}").mock(return_value=httpx.Response(204))

        with pytest.raises(ToolError, match="not confirmed"):
            await delete_activity(
                ctx_decline(),
                activity=DeleteActivityInput(kind="note", activity_id=_NOTE_ID),
                get_activity_detail_query=_detail_query(client),
                delete_activity_command=get_delete_activity_command_factory(client),
                elicitation=get_elicitation(),
            )

        assert route.call_count == 0

    @respx.mock
    async def test_elicit_cancel_does_not_delete(self, client: BackstopClient) -> None:
        respx.get(f"{BASE_URL}/entity-activity-details/{_NOTE_ID}").mock(
            return_value=httpx.Response(
                200,
                json=_detail_document(_NOTE_ID, type="note", title="Follow-up note"),
            )
        )
        route = respx.delete(f"{BASE_URL}/notes/{_NOTE_ID}").mock(return_value=httpx.Response(204))

        with pytest.raises(ToolError, match="not confirmed"):
            await delete_activity(
                ctx_cancel(),
                activity=DeleteActivityInput(kind="note", activity_id=_NOTE_ID),
                get_activity_detail_query=_detail_query(client),
                delete_activity_command=get_delete_activity_command_factory(client),
                elicitation=get_elicitation(),
            )

        assert route.call_count == 0

    @respx.mock
    async def test_choosing_keep_does_not_delete(self, client: BackstopClient) -> None:
        respx.get(f"{BASE_URL}/entity-activity-details/{_NOTE_ID}").mock(
            return_value=httpx.Response(
                200,
                json=_detail_document(_NOTE_ID, type="note", title="Follow-up note"),
            )
        )
        route = respx.delete(f"{BASE_URL}/notes/{_NOTE_ID}").mock(return_value=httpx.Response(204))

        with pytest.raises(ToolError, match="not confirmed"):
            await delete_activity(
                ctx_keep(),
                activity=DeleteActivityInput(kind="note", activity_id=_NOTE_ID),
                get_activity_detail_query=_detail_query(client),
                delete_activity_command=get_delete_activity_command_factory(client),
                elicitation=get_elicitation(),
            )

        assert route.call_count == 0

    @respx.mock
    async def test_a_client_that_refuses_to_elicit_does_not_delete(
        self, client: BackstopClient
    ) -> None:
        respx.get(f"{BASE_URL}/entity-activity-details/{_NOTE_ID}").mock(
            return_value=httpx.Response(
                200,
                json=_detail_document(_NOTE_ID, type="note", title="Follow-up note"),
            )
        )
        route = respx.delete(f"{BASE_URL}/notes/{_NOTE_ID}").mock(return_value=httpx.Response(204))

        with pytest.raises(NotConfirmedError, match="was not deleted"):
            await delete_activity(
                ctx_unsupported(),
                activity=DeleteActivityInput(kind="note", activity_id=_NOTE_ID),
                get_activity_detail_query=_detail_query(client),
                delete_activity_command=get_delete_activity_command_factory(client),
                elicitation=get_elicitation(),
            )

        assert route.call_count == 0

    @respx.mock
    async def test_missing_note_404_does_not_delete(self, client: BackstopClient) -> None:
        respx.get(f"{BASE_URL}/entity-activity-details/{_NOTE_ID}").mock(
            return_value=httpx.Response(200, json={"data": None})
        )
        route = respx.delete(f"{BASE_URL}/notes/{_NOTE_ID}").mock(return_value=httpx.Response(204))

        with pytest.raises(BackstopApiError) as raised:
            await delete_activity(
                ctx_confirm(),
                activity=DeleteActivityInput(kind="note", activity_id=_NOTE_ID),
                get_activity_detail_query=_detail_query(client),
                delete_activity_command=get_delete_activity_command_factory(client),
                elicitation=get_elicitation(),
            )

        assert raised.value.status_code == 404
        assert route.call_count == 0

    @respx.mock
    async def test_email_history_handle_elicits_without_detail_then_deletes(
        self, client: BackstopClient
    ) -> None:
        details = respx.get(url__regex=r".*/entity-activity-details/.*").mock(
            return_value=httpx.Response(200, json=_detail_document(_EMAIL_ID))
        )
        route = respx.delete(f"{BASE_URL}/emails/{_EMAIL_ID}").mock(
            return_value=httpx.Response(204)
        )
        prompts: list[str] = []

        result = tool_model(
            await delete_activity(
                ctx_confirm(prompts),
                activity=DeleteActivityInput(kind="email", activity_id=f"emails_{_EMAIL_ID}"),
                get_activity_detail_query=_detail_query(client),
                delete_activity_command=get_delete_activity_command_factory(client),
                elicitation=get_elicitation(),
            ),
            DeletedActivityResponse,
        )

        assert result.id == _EMAIL_ID
        assert result.resource_type == "emails"
        assert details.call_count == 0
        assert route.call_count == 1
        assert _EMAIL_ID in prompts[0]
        assert "email" in prompts[0]
