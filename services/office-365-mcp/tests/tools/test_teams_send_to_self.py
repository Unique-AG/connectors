import json
from collections.abc import Mapping, Sequence
from typing import cast

import httpx
import pytest
import respx
from fastmcp import FastMCP
from fastmcp.exceptions import ValidationError
from fastmcp.tools import Tool
from msgraph.graph_service_client import GraphServiceClient
from respx.models import Call

from office_365_mcp.graph_client import GraphForbidden, GraphUnavailable
from office_365_mcp.shared.seam import WRITE_ADDITIVE
from office_365_mcp.tools import teams_send_to_self as sender
from office_365_mcp.tools.teams_send_to_self import send_to_self

from .conftest import TEAMS_SENDER, message_payload

_SELF_CHAT_PATH = "/chats/48%3Anotes/messages"

_MESSAGE = "<p>Reminder: send the board pack on Friday.</p>"
_SENT_MESSAGE_ID = "1770000000042"

_OTHER_CHAT_ID = "19:release@thread.v2"
_OTHER_USER_ID = "00000000-0000-4000-8000-000000000003"


def _posts(graph: respx.MockRouter) -> respx.Route:
    return graph.post(_SELF_CHAT_PATH).mock(
        return_value=httpx.Response(
            201,
            json=message_payload(
                message_id=_SENT_MESSAGE_ID,
                content=_MESSAGE,
                sender=TEAMS_SENDER,
            ),
        )
    )


async def _registered(transport: httpx.AsyncClient) -> Tool:
    mcp: FastMCP = FastMCP(name="schema-under-test")
    sender.register(mcp, transport)
    tool = await mcp.get_tool(sender.TOOL_NAME)
    assert tool is not None, "register left the tool off the server"
    return tool


class TestWhereTheMessageGoes:
    async def test_the_message_goes_to_the_self_chat_in_one_call(
        self, client: GraphServiceClient, graph: respx.MockRouter
    ) -> None:
        post = _posts(graph)

        _ = await send_to_self(client, body_html=_MESSAGE)

        assert post.call_count == 1
        made = cast("Sequence[Call]", graph.calls)
        assert [(call.request.method, call.request.url.raw_path) for call in made] == [
            ("POST", b"/v1.0" + _SELF_CHAT_PATH.encode())
        ]

    async def test_the_post_body_carries_the_html_unchanged_and_no_mention(
        self, client: GraphServiceClient, graph: respx.MockRouter
    ) -> None:
        post = _posts(graph)

        _ = await send_to_self(client, body_html=_MESSAGE)

        body = cast("Mapping[str, object]", json.loads(post.calls.last.request.content))
        assert body["body"] == {"content": _MESSAGE, "contentType": "html"}
        assert "mentions" not in body
        assert "attachments" not in body

    @pytest.mark.parametrize(
        "elsewhere",
        [
            {"chat_id": _OTHER_CHAT_ID},
            {"user_id": _OTHER_USER_ID},
            {"mentions": [{"user_id": _OTHER_USER_ID, "name": "Jane Smith"}]},
            {"team_id": "00000000-0000-4000-8000-000000000009", "channel_id": "19:general"},
        ],
    )
    async def test_an_input_that_names_another_destination_is_refused_and_sends_nothing(
        self,
        transport: httpx.AsyncClient,
        graph: respx.MockRouter,
        elsewhere: Mapping[str, object],
    ) -> None:
        _ = _posts(graph)
        tool = await _registered(transport)

        with pytest.raises(ValidationError, match="Unexpected keyword argument"):
            _ = await tool.run({"body_html": _MESSAGE, **elsewhere})

        assert len(graph.calls) == 0, "a call that named another destination reached Graph"


class TestWhatItAnswers:
    async def test_the_answer_carries_a_handle_to_the_self_chat(
        self, client: GraphServiceClient, graph: respx.MockRouter
    ) -> None:
        _ = _posts(graph)

        answer = await send_to_self(client, body_html=_MESSAGE)

        assert answer.message_id == _SENT_MESSAGE_ID
        assert answer.chat_id == "48:notes"
        assert answer.uri == "teams:///chats/48%3Anotes/messages/1770000000042"


class TestTheFailuresItPassesOn:
    @pytest.mark.usefixtures("retry_sleeps")
    async def test_a_post_graph_answers_503_is_never_sent_a_second_time(
        self, client: GraphServiceClient, graph: respx.MockRouter
    ) -> None:
        post = graph.post(_SELF_CHAT_PATH).mock(return_value=httpx.Response(503))

        with pytest.raises(GraphUnavailable):
            _ = await send_to_self(client, body_html=_MESSAGE)

        assert post.call_count == 1

    async def test_a_refused_post_is_a_forbidden(
        self, client: GraphServiceClient, graph: respx.MockRouter
    ) -> None:
        _ = graph.post(_SELF_CHAT_PATH).mock(
            return_value=httpx.Response(
                403, json={"error": {"code": "Forbidden", "message": "denied"}}
            )
        )

        with pytest.raises(GraphForbidden):
            _ = await send_to_self(client, body_html=_MESSAGE)


class TestHowItDeclaresItself:
    def test_it_needs_only_the_chat_send_permission(self) -> None:
        assert sender.GRAPH_PERMISSIONS == ("ChatMessage.Send",)

    def test_it_is_only_in_its_own_preset(self) -> None:
        assert sender.PRESETS == ("teams-self",)

    async def test_its_only_argument_is_the_message(self, transport: httpx.AsyncClient) -> None:
        tool = await _registered(transport)

        properties = cast("Mapping[str, object]", tool.parameters["properties"])
        assert set(properties) == {"body_html"}
        assert tool.parameters["required"] == ["body_html"]

    async def test_it_announces_itself_as_an_addition(self, transport: httpx.AsyncClient) -> None:
        tool = await _registered(transport)

        annotations = tool.annotations
        assert annotations is not None
        assert annotations.read_only_hint is WRITE_ADDITIVE["readOnlyHint"]
        assert annotations.destructive_hint is WRITE_ADDITIVE["destructiveHint"]

    async def test_the_description_says_it_sends_without_asking_and_to_nobody_else(
        self, transport: httpx.AsyncClient
    ) -> None:
        tool = await _registered(transport)

        description = " ".join((tool.description or "").split())
        assert "Only the signed-in user receives the message." in description
        assert "This tool does not ask the user to agree before it sends." in description
        assert "notify, remind or send something to themselves" in description
