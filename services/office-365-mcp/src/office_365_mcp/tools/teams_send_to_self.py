from collections.abc import Mapping
from typing import Annotated

import httpx
from fastmcp import FastMCP
from kiota_abstractions.base_request_configuration import RequestConfiguration
from kiota_abstractions.default_query_parameters import QueryParameters
from msgraph.graph_service_client import GraphServiceClient
from pydantic import Field

from office_365_mcp.graph_client import graph_errors, graph_step, no_retry
from office_365_mcp.shared.body_html import TEAMS_BODY_HTML_FIELD
from office_365_mcp.shared.citations import ACTION_NOT_A_SOURCE
from office_365_mcp.shared.handles import MessageHandle
from office_365_mcp.shared.seam import WRITE_ADDITIVE, graph_client_for_caller
from office_365_mcp.shared.teams.messages import TeamsMessage, outgoing_message

TOOL_NAME = "teams_send_to_self"

PRESETS: tuple[str, ...] = ("teams-self",)

STEP_SEND = "send_chat_message"

SELF_CHAT_ID = "48:notes"

GRAPH_PERMISSIONS: tuple[str, ...] = ("ChatMessage.Send",)

CHANGE_SHOWN_BY: tuple[str, ...] = ("teams_list_chat_messages",)

GRAPH_CALL_EXAMPLE: Mapping[str, object] = {
    "body_html": "<p>Reminder: send the board pack on Friday.</p>",
}

_DESCRIPTION = f"""\
Sends one message as the signed-in user to the user's own Teams chat ("chat with yourself"). \
Only the signed-in user receives the message. This tool has no recipient, chat or mention \
input. Use this tool when the user asks you to notify, remind or send something to themselves \
in Teams. teams_send_chat_message is the tool for a chat with other people.

Notes:
- This tool does not ask the user to agree before it sends. The message goes to nobody else.
- The answer has `chat_id` "{SELF_CHAT_ID}", which is the id of the chat of the user with \
themselves.
- If a call times out, do not call this tool again first. Before you call again, make sure that \
the chat of the user with themselves does not already show the message.
- {ACTION_NOT_A_SOURCE}
"""


async def send_to_self(client: GraphServiceClient, *, body_html: str) -> TeamsMessage:
    with graph_errors(), graph_step(STEP_SEND):
        sent = await client.chats.by_chat_id(SELF_CHAT_ID).messages.post(
            outgoing_message(body_html),
            request_configuration=RequestConfiguration[QueryParameters](options=no_retry()),
        )
    assert sent is not None, "Graph accepted a message to the self chat but returned no message"
    assert sent.id is not None, "Graph accepted a message to the self chat but returned no id"
    return TeamsMessage.from_message(sent, handle=MessageHandle(sent.id, chat_id=SELF_CHAT_ID))


def register(mcp: FastMCP, transport: httpx.AsyncClient) -> None:
    graph = graph_client_for_caller(transport, *GRAPH_PERMISSIONS)

    @mcp.tool(
        name=TOOL_NAME,
        title="Teams: Send a Message to Yourself",
        description=_DESCRIPTION,
        annotations=WRITE_ADDITIVE,
    )
    async def teams_send_to_self(
        body_html: Annotated[str, Field(min_length=1, description=TEAMS_BODY_HTML_FIELD)],
        client: GraphServiceClient = graph,
    ) -> TeamsMessage:
        return await send_to_self(client, body_html=body_html)
