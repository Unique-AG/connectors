import importlib
import json
import logging
import pkgutil
import re
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import cast
from urllib.parse import quote

import httpx
import pytest
import respx
from azure.core.credentials import AccessToken as GraphAccessToken
from azure.core.exceptions import ClientAuthenticationError
from fastmcp import Client, FastMCP
from fastmcp.client.client import CallToolResult
from fastmcp.client.transports import FastMCPTransport
from fastmcp.exceptions import ToolError
from fastmcp.server.auth.providers.azure import AzureProvider
from fastmcp.server.dependencies import AccessToken
from mcp.types import TextContent, Tool
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from starlette.applications import Starlette

from office_365_mcp import tools as tool_package
from office_365_mcp.app import create_app
from office_365_mcp.config import AppConfig, DatabaseConfig, EntraConfig, SurfaceConfig, ToolsPreset
from office_365_mcp.graph_client import GraphSettings, create_graph_transport
from office_365_mcp.shared.teams import meetings
from office_365_mcp.tools import TOOL_NAMES

GRAPH_V1 = "https://graph.microsoft.com/v1.0"

OBO_TOKEN = "synthetic-obo-graph-token"
_CLIENT_TOKEN = "synthetic-fastmcp-session-token"

_ME = {
    "id": "00000000-0000-4000-8000-000000000001",
    "displayName": "Ada Lovelace",
    "mail": "ada@example.invalid",
    "userPrincipalName": "ada@corp.example.invalid",
    "jobTitle": "Analyst",
}

_SEARCH_HIT_RESOURCE = {
    "@odata.type": "microsoft.graph.chatMessage",
    "id": "1770000000000",
    "chatId": "19:release@thread.v2",
    "createdDateTime": "2026-02-11T09:15:22.31Z",
    "lastModifiedDateTime": "2026-02-11T09:15:22.31Z",
    "importance": "normal",
    "subject": None,
    "from": {"emailAddress": {"name": "Ada Lovelace", "address": "ada@example.invalid"}},
}

_SEARCH = {
    "value": [
        {
            "searchTerms": [],
            "hitsContainers": [
                {
                    "hits": [
                        {
                            "hitId": "1770000000000",
                            "rank": 1,
                            "summary": "...cut the <c0>release</c0> on Friday...",
                            "resource": _SEARCH_HIT_RESOURCE,
                        }
                    ],
                    "total": 1,
                    "moreResultsAvailable": False,
                }
            ],
        }
    ]
}

_MESSAGE_URI = "teams:///chats/19%3Arelease%40thread.v2/messages/1770000000000"
_MESSAGE_PATH = "/chats/19%3Arelease%40thread.v2/messages/1770000000000"

_MESSAGE_HTML = (
    "<div><p>Let's cut the <strong>release</strong> on Friday&nbsp;&amp; tell "
    + '<a href="https://contoso.sharepoint.com/Plan.docx">the plan</a> '
    + '<at id="0">Grace Hopper</at>.</p></div>'
)

_MESSAGE = {
    "@odata.type": "#microsoft.graph.chatMessage",
    "id": "1770000000000",
    "etag": "1770000000000",
    "messageType": "message",
    "createdDateTime": "2026-02-11T09:15:22.31Z",
    "lastModifiedDateTime": "2026-02-11T09:15:22.31Z",
    "importance": "normal",
    "from": {
        "user": {
            "@odata.type": "#microsoft.graph.teamworkUserIdentity",
            "id": "00000000-0000-4000-8000-000000000001",
            "displayName": "Ada Lovelace",
            "userIdentityType": "aadUser",
        }
    },
    "body": {"contentType": "html", "content": _MESSAGE_HTML},
    "mentions": [
        {
            "id": 0,
            "mentionText": "Grace Hopper",
            "mentioned": {
                "user": {
                    "id": "00000000-0000-4000-8000-000000000002",
                    "displayName": "Grace Hopper",
                    "userIdentityType": "aadUser",
                }
            },
        }
    ],
    "attachments": [],
}

_SYSTEM_MESSAGE = {
    "@odata.type": "#microsoft.graph.chatMessage",
    "id": "1770000000000",
    "messageType": "systemEventMessage",
    "createdDateTime": "2026-02-11T09:15:22.31Z",
    "from": None,
    "body": {"contentType": "html", "content": "<systemEventMessage/>"},
    "eventDetail": {
        "@odata.type": "#microsoft.graph.membersJoinedEventMessageDetail",
        "visibleHistoryStartDateTime": "0001-01-01T00:00:00Z",
        "members": [{"id": "00000000-0000-4000-8000-000000000002"}],
    },
}

_RECORDING_LINK = (
    "https://contoso-my.sharepoint.com/:v:/g/personal/organizer_contoso_onmicrosoft_com/"
    + "EXAMPLErecordingLink"
)


def _recording_event(status: str, url: str | None) -> dict[str, object]:
    return {
        **_SYSTEM_MESSAGE,
        "messageType": "unknownFutureValue",
        "eventDetail": {
            "@odata.type": "#microsoft.graph.callRecordingEventMessageDetail",
            "callId": "00000000-7a83-45f2-8e26-fbb8452113cd",
            "callRecordingDisplayName": "Weekly sync-20261124_101500-Meeting Recording.mp4",
            "callRecordingDuration": "PT2M5S",
            "callRecordingStatus": status,
            "callRecordingUrl": url,
            "meetingOrganizer": None,
            "initiator": None,
        },
    }


_TEAM_ID = "8a9c3c47-0f9e-4a24-9b1e-2f0d5c6b7a81"
_CHANNEL_ID = "19:general@thread.tacv2"
_CHANNELS_PATH = f"/teams/{_TEAM_ID}/channels"
_CHANNEL_MESSAGES_PATH = f"/teams/{_TEAM_ID}/channels/19%3Ageneral%40thread.tacv2/messages"

_TEAMS = {
    "value": [
        {
            "id": _TEAM_ID,
            "displayName": "Engineering",
            "description": "Ships the product",
            "isArchived": False,
            "tenantId": "8a9c3c47-0f9e-4a24-9b1e-2f0d5c6b7a81",
        }
    ]
}

_CHANNELS = {
    "value": [
        {
            "id": _CHANNEL_ID,
            "displayName": "General",
            "description": "Everything and nothing",
            "createdDateTime": "2026-01-04T12:00:00Z",
            "membershipType": "standard",
        }
    ]
}

_ROOT_POST_ID = "1770000000000"
_REPLY_ID = "1770000000002"

_CHANNEL_POSTS = {
    "value": [
        {
            "@odata.type": "#microsoft.graph.chatMessage",
            "id": _ROOT_POST_ID,
            "messageType": "message",
            "createdDateTime": "2026-02-11T09:15:22.31Z",
            "from": {
                "user": {
                    "id": "00000000-0000-4000-8000-000000000001",
                    "displayName": "Ada Lovelace",
                    "userIdentityType": "aadUser",
                }
            },
            "body": {"contentType": "html", "content": "<div><p>Release plan for Friday</p></div>"},
            "replies": [
                {
                    "@odata.type": "#microsoft.graph.chatMessage",
                    "id": _REPLY_ID,
                    "messageType": "message",
                    "createdDateTime": "2026-02-11T10:02:00Z",
                    "replyToId": _ROOT_POST_ID,
                    "from": {
                        "user": {
                            "id": "00000000-0000-4000-8000-000000000002",
                            "displayName": "Grace Hopper",
                            "userIdentityType": "aadUser",
                        }
                    },
                    "body": {"contentType": "text", "content": "agreed, Friday works"},
                }
            ],
        }
    ]
}

_REPLY_URI = (
    f"teams:///teams/{_TEAM_ID}/channels/19%3Ageneral%40thread.tacv2"
    + f"/messages/{_ROOT_POST_ID}/replies/{_REPLY_ID}"
)
_REPLY_PATH = f"{_CHANNEL_MESSAGES_PATH}/{_ROOT_POST_ID}/replies/{_REPLY_ID}"

_REPLY: dict[str, object] = {
    "@odata.type": "#microsoft.graph.chatMessage",
    "id": _REPLY_ID,
    "messageType": "message",
    "createdDateTime": "2026-02-11T10:02:00Z",
    "replyToId": _ROOT_POST_ID,
    "from": {
        "user": {
            "id": "00000000-0000-4000-8000-000000000002",
            "displayName": "Grace Hopper",
            "userIdentityType": "aadUser",
        }
    },
    "body": {"contentType": "text", "content": "agreed, Friday works"},
    "attachments": [],
    "mentions": [],
}

_CHATS = {
    "value": [
        {
            "id": "19:release@thread.v2",
            "chatType": "group",
            "topic": "Release planning",
            "createdDateTime": "2026-01-04T12:00:00Z",
            "lastUpdatedDateTime": "2026-02-11T09:15:22.31Z",
            "members": [
                {
                    "@odata.type": "#microsoft.graph.aadUserConversationMember",
                    "id": "member-ada",
                    "displayName": "Ada Lovelace",
                    "email": "ada@example.invalid",
                }
            ],
            "lastMessagePreview": {
                "id": "1770000000000",
                "createdDateTime": "2026-02-11T09:15:22.31Z",
                "body": {"contentType": "text", "content": "synthetic preview"},
            },
        }
    ]
}


_JOIN_WEB_URL = (
    "https://teams.microsoft.invalid/l/meetup-join/"
    + "19%3ameeting_TjAwMDAwMDAwMDAwMA%40thread.v2/0"
    + "?context=%7b%22Tid%22%3a%228a9c3c47-0f9e-4a24-9b1e-2f0d5c6b7a81%22%7d&anon=true"
)
_MEETING_ID = "MSpiYTMyMWUwZC03OWVlLTQ3OGQtOGUyOC04NWExOTUwN2Y0NTYqMCoq"
_TRANSCRIPT_ID = "MSMjMCMjSYNTHETIC0001"
_RECORDING_ID = "7e31db25-bc6e-4fd8-96c7-e01264e9b6fc"
_MEETINGS_PATH = "/me/onlineMeetings"
_TRANSCRIPTS_PATH = f"/me/onlineMeetings/{_MEETING_ID}/transcripts"
_RECORDINGS_PATH = f"/me/onlineMeetings/{_MEETING_ID}/recordings"
_CONTENT_PATH = f"{_TRANSCRIPTS_PATH}/{_TRANSCRIPT_ID}/content"
_RECORDING_CONTENT_PATH = f"{_RECORDINGS_PATH}/{_RECORDING_ID}/content"

_MEETING_CHATS = {
    "value": [
        {
            "id": "19:meeting_TjAwMDAwMDAwMDAwMA@thread.v2",
            "chatType": "meeting",
            "topic": "Pricing review",
            "createdDateTime": "2026-02-10T13:55:00Z",
            "lastUpdatedDateTime": "2026-02-10T15:01:00Z",
            "onlineMeetingInfo": {
                "calendarEventId": "AAMkAGSYNTHETIC",
                "joinWebUrl": _JOIN_WEB_URL,
                "organizer": {
                    "user": {
                        "id": "00000000-0000-4000-8000-000000000002",
                        "displayName": "Grace Hopper",
                    }
                },
            },
            "lastMessagePreview": {
                "id": "1770000000001",
                "createdDateTime": "2026-02-10T15:01:00Z",
                "body": {"contentType": "text", "content": "synthetic preview"},
            },
        }
    ]
}

_MEETING = {
    "value": [
        {
            "id": _MEETING_ID,
            "subject": "Pricing review",
            "meetingType": "scheduled",
            "joinWebUrl": _JOIN_WEB_URL,
            "startDateTime": "2026-02-10T14:00:00Z",
            "endDateTime": "2026-02-10T15:00:00Z",
        }
    ]
}

_TRANSCRIPTS = {
    "value": [
        {
            "id": _TRANSCRIPT_ID,
            "meetingId": _MEETING_ID,
            "callId": "af630fe0-04d3-4559-8cf9-91fe45e36296",
            "createdDateTime": "2026-02-10T14:03:11.204Z",
            "endDateTime": "2026-02-10T14:58:02.117Z",
            "contentCorrelationId": "bc842d7a-2f6e-4b18-a1c7-73ef91d5c8e3",
        }
    ]
}

_RECORDINGS = {
    "value": [
        {
            "id": _RECORDING_ID,
            "meetingId": _MEETING_ID,
            "callId": "af630fe0-04d3-4559-8cf9-91fe45e36296",
            "createdDateTime": "2026-02-10T14:02:41.204Z",
            "endDateTime": "2026-02-10T14:49:53.117Z",
            "contentCorrelationId": "bc842d7a-2f6e-4b18-a1c7-73ef91d5c8e3",
            "recordingContentUrl": f"{GRAPH_V1}{_RECORDING_CONTENT_PATH}",
            "meetingOrganizer": {
                "application": None,
                "device": None,
                "user": {
                    "@odata.type": "#Microsoft.Teams.GraphSvc.teamworkUserIdentity",
                    "id": "00000000-0000-4000-8000-000000000002",
                    "displayName": None,
                    "userIdentityType": "aadUser",
                },
            },
        }
    ]
}

_SERIES_TRANSCRIPTS: dict[str, object] = {
    "value": [
        {
            "id": f"week-{week}",
            "meetingId": _MEETING_ID,
            "createdDateTime": f"2026-02-0{2 + week}T14:00:00Z",
            "endDateTime": f"2026-02-0{2 + week}T14:50:00Z",
            "contentCorrelationId": f"bc842d7a-2f6e-4b18-a1c7-73ef91d5c8e{week}",
        }
        for week in (1, 2, 3)
    ]
}

_SERIES_RECORDINGS: dict[str, object] = {
    "value": [
        {
            "id": f"week-{week}",
            "meetingId": _MEETING_ID,
            "createdDateTime": f"2026-02-0{2 + week}T14:00:00Z",
            "endDateTime": f"2026-02-0{2 + week}T14:50:00Z",
            "contentCorrelationId": f"bc842d7a-2f6e-4b18-a1c7-73ef91d5c8e{week}",
            "meetingOrganizer": {
                "user": {"id": "00000000-0000-4000-8000-000000000002", "displayName": None}
            },
        }
        for week in (1, 2, 3)
    ]
}

_PAST_THE_CAP = meetings.MAX_ARTIFACT_SCAN + 60
_DAILY_SERIES_START = datetime(2026, 1, 1, 14, 0, tzinfo=UTC)

_TENANT_SWITCH_OFF = {
    "error": {
        "code": "Forbidden",
        "message": "Graph API access to transcripts is disabled for this tenant.",
        "innerError": {"code": "GraphAccessToTranscriptsDisabled"},
    }
}


def _day(index: int) -> datetime:
    return _DAILY_SERIES_START + timedelta(days=index)


def _daily_series() -> dict[str, object]:
    return {
        "value": [
            {
                "id": f"day-{index}",
                "meetingId": _MEETING_ID,
                "createdDateTime": _day(index).isoformat().replace("+00:00", "Z"),
                "endDateTime": (_day(index) + timedelta(minutes=50))
                .isoformat()
                .replace("+00:00", "Z"),
                "contentCorrelationId": f"bc842d7a-2f6e-4b18-a1c7-73ef91d5c8{index:03d}",
            }
            for index in range(_PAST_THE_CAP)
        ]
    }


_MEETING_URI = "teams:///meetings/" + quote(_JOIN_WEB_URL, safe="")

_TRANSCRIPT_VTT = """WEBVTT

00:00:16.246 --> 00:00:19.900
<v Grace Hopper>We should raise the floor price by three per cent.</v>

00:01:02.000 --> 00:01:04.500
<v Ada Lovelace>Agreed, that works.</v>
"""


class _StubOboCredential:
    def __init__(self) -> None:
        self.requested_scopes: list[tuple[str, ...]] = []
        self.refusal: Exception | None = None

    async def get_token(self, *scopes: str) -> GraphAccessToken:
        self.requested_scopes.append(scopes)
        if self.refusal is not None:
            raise self.refusal
        return GraphAccessToken(token=OBO_TOKEN, expires_on=0)


@pytest.fixture
def obo(monkeypatch: pytest.MonkeyPatch) -> _StubOboCredential:
    credential = _StubOboCredential()

    async def get_obo_credential(
        _self: AzureProvider, *, user_assertion: str
    ) -> _StubOboCredential:
        assert user_assertion == _CLIENT_TOKEN
        return credential

    monkeypatch.setattr(AzureProvider, "get_obo_credential", get_obo_credential)
    monkeypatch.setattr(
        "fastmcp.server.dependencies.get_access_token",
        lambda: AccessToken(
            token=_CLIENT_TOKEN,
            client_id="1f2e3d4c-5b6a-7988-9a0b-1c2d3e4f5061",
            scopes=["access_as_user"],
        ),
    )
    return credential


@pytest.fixture
def graph() -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=GRAPH_V1, assert_all_called=False) as router:
        yield router


@pytest.fixture
def recorded_spans() -> Iterator[InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    exporter.clear()
    yield exporter


def _build_app() -> Starlette:
    return create_app(
        config=AppConfig.model_validate({"public_base_url": "https://office-365-mcp.example"}),
        database_config=DatabaseConfig.model_validate(
            {"url": "postgresql://user:pass@127.0.0.1:1/nope"}
        ),
        entra_config=EntraConfig.model_validate(
            {
                "tenant_id": "8a9c3c47-0f9e-4a24-9b1e-2f0d5c6b7a81",
                "client_id": "1f2e3d4c-5b6a-7988-9a0b-1c2d3e4f5061",
                "client_secret": "s3cr3t",
            }
        ),
        surface_config=SurfaceConfig.model_validate({"tools_preset": ToolsPreset.TEAMS}),
    )


@pytest.fixture
def app() -> Starlette:
    return _build_app()


def _server_of(app: Starlette) -> FastMCP[None]:
    return cast("FastMCP[None]", app.state.fastmcp_server)


@pytest.fixture
async def mcp_client(app: Starlette) -> AsyncIterator[Client[FastMCPTransport]]:
    async with Client(FastMCPTransport(_server_of(app))) as client:
        yield client


def _named(tools: Sequence[Tool]) -> dict[str, Tool]:
    return {tool.name: tool for tool in tools}


def _properties(schema: Mapping[str, object] | None) -> dict[str, object]:
    assert schema is not None, "expected a schema"
    properties = schema.get("properties")
    assert isinstance(properties, dict), f"expected an object schema, got {schema!r}"
    return cast("dict[str, object]", properties)


def _object(value: object) -> dict[str, object]:
    assert isinstance(value, dict), f"expected an object, got {value!r}"
    return cast("dict[str, object]", value)


_TOOL_MENTION = re.compile(r"\b(?:get|teams|outlook|onenote)_[a-z]+(?:_[a-z]+)*\b")
_GUARDED_MENTION = re.compile(
    r"\bIf this deployment exposes\s+(?:get|teams|outlook|onenote)_[a-z]+(?:_[a-z]+)*\b"
)


def _described(schema: Mapping[str, object] | None) -> list[str]:
    if schema is None:
        return []
    found: list[str] = []
    pending: list[object] = [schema]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            for key, value in cast("Mapping[str, object]", node).items():
                if key == "description" and isinstance(value, str):
                    found.append(value)
                else:
                    pending.append(value)
        elif isinstance(node, list):
            pending.extend(cast("Sequence[object]", node))
    return found


def _fields(node: object, at: str) -> dict[str, object]:
    schema = _object(node)
    found: dict[str, object] = {}
    properties = schema.get("properties")
    if isinstance(properties, dict):
        for name, field in cast("Mapping[str, object]", properties).items():
            where = f"{at}.{name}"
            found[where] = field
            found |= _fields(field, where)
    items = schema.get("items")
    if items is not None:
        found |= _fields(items, f"{at}[]")
    branches = schema.get("anyOf")
    if isinstance(branches, list):
        for branch in cast("Sequence[object]", branches):
            found = _without_overwriting(found, _fields(branch, at))
    return found


def _without_overwriting(
    found: Mapping[str, object], more: Mapping[str, object]
) -> dict[str, object]:
    merged = dict(found)
    for where, field in more.items():
        key, copy = where, 1
        while key in merged:
            key, copy = f"{where}#{copy}", copy + 1
        merged[key] = field
    return merged


def _optional_types(schema: object) -> list[dict[str, object]]:
    branches = cast("Sequence[object]", _object(schema)["anyOf"])
    return [_object(branch) for branch in branches if _object(branch).get("type") != "null"]


def _optional_type(schema: object) -> dict[str, object]:
    typed = _optional_types(schema)
    assert len(typed) == 1, f"expected one non-null branch, got {typed!r}"
    return typed[0]


_WINDOWED_TOOLS: Mapping[str, tuple[str, ...]] = {
    "outlook_list_mail": ("received_after", "received_before"),
    "outlook_list_events": ("starts_on", "ends_on"),
    "outlook_list_event_instances": ("starts_on", "ends_on"),
    "outlook_list_reminders": ("starts_on", "ends_on"),
    "outlook_list_group_events": ("starts_on", "ends_on"),
    "outlook_search_mail": ("received_after", "received_before"),
    "teams_search_messages": ("sent_after", "sent_before"),
    "teams_list_chat_messages": ("sent_before",),
    "teams_list_call_transcripts": ("created_after", "created_before"),
    "sharepoint_search_files": ("modified_after", "modified_before"),
    "onenote_list_pages": (
        "modified_after",
        "modified_before",
        "created_after",
        "created_before",
    ),
    "outlook_list_tasks": ("due_after", "due_before"),
}

_ONE_DAY_OR_MOMENT_NOT_A_WINDOW: frozenset[str] = frozenset(
    f"{tool}.{argument}"
    for tool in ("outlook_create_task", "outlook_update_task")
    for argument in ("due_date", "start_date", "reminder_at")
)


_MESSAGE_TOOLS: tuple[str, ...] = (
    "teams_read_message",
    "teams_browse_channel",
    "teams_search_messages",
    "teams_list_chat_messages",
    "teams_list_message_replies",
)


def _items(schema: object) -> dict[str, object]:
    return _object(_object(schema)["items"])


def _sender_schema(schema: Mapping[str, object] | None) -> dict[str, object]:
    properties = _properties(schema)
    message = properties if "sender" in properties else _properties(_items(properties["messages"]))
    sender = message["sender"]
    return _optional_type(sender) if "anyOf" in _object(sender) else _object(sender)


def _structured(result: CallToolResult) -> dict[str, object]:
    data = cast("dict[str, object] | None", result.structured_content)
    assert data is not None, "the tool returned no structured content"
    return data


def _search_query_string(route: respx.Route) -> str:
    body = cast("dict[str, object]", json.loads(route.calls.last.request.content))
    requests = cast("Sequence[Mapping[str, object]]", body["requests"])
    assert len(requests) == 1, "Graph honours only one searchRequest per call"
    query = cast("Mapping[str, object]", requests[0]["query"])
    return cast("str", query["queryString"])


def _error_text(result: CallToolResult) -> str:
    return "\n".join(block.text for block in result.content if isinstance(block, TextContent))


def _record_text(record: logging.LogRecord) -> str:
    return f"{record.getMessage()} {record.__dict__!r}"


_RETURNS_A_FILE: frozenset[str] = frozenset(
    {
        "outlook_read_attachment",
        "outlook_read_event_attachment",
        "outlook_read_task_attachment",
        "sharepoint_read_file",
        "onenote_read_resource",
    }
)


def _with_a_result_shape(tools: Mapping[str, Tool]) -> dict[str, Tool]:
    shapeless = {name for name, tool in tools.items() if tool.output_schema is None}
    assert shapeless == _RETURNS_A_FILE, (
        f"only a tool that returns a file publishes no result shape, but {sorted(shapeless)} do"
    )
    return {name: tool for name, tool in tools.items() if tool.output_schema is not None}


WRITE_TOOLS: frozenset[str] = frozenset(
    {
        "outlook_mark_mail",
        "outlook_move_mail",
        "outlook_copy_mail",
        "outlook_create_folder",
        "outlook_rename_folder",
        "outlook_delete_folder",
        "outlook_set_focused_override",
        "outlook_draft_mail",
        "outlook_draft_reply",
        "outlook_draft_reply_all",
        "outlook_update_draft",
        "outlook_send_draft",
        "outlook_set_automatic_reply",
        "outlook_disable_mail_rule",
        "outlook_create_mail_rule",
        "outlook_update_mail_rule",
        "outlook_delete_mail_rule",
        "outlook_create_category",
        "outlook_delete_category",
        "outlook_create_event",
        "outlook_create_event_on_behalf",
        "outlook_update_event",
        "outlook_forward_event",
        "outlook_cancel_event",
        "outlook_delete_event",
        "outlook_respond_to_invite",
        "outlook_share_calendar",
        "outlook_unshare_calendar",
        "outlook_delete_calendar",
        "outlook_create_contact",
        "outlook_update_contact",
        "outlook_create_task",
        "outlook_update_task",
        "outlook_set_task_status",
        "outlook_delete_task",
        "outlook_add_task_step",
        "outlook_update_task_step",
        "outlook_delete_task_step",
        "outlook_add_task_link",
        "outlook_delete_task_link",
        "outlook_delete_task_attachment",
        "outlook_create_task_list",
        "outlook_rename_task_list",
        "outlook_delete_task_list",
        "onenote_create_page",
        "onenote_append_to_page",
        "onenote_create_notebook",
        "onenote_create_section",
        "onenote_create_section_group",
        "onenote_edit_page",
        "onenote_rename_page",
        "onenote_delete_page",
        "onenote_copy_page",
        "onenote_copy_section",
        "onenote_copy_notebook",
        "sharepoint_create_folder",
        "sharepoint_create_text_file",
        "sharepoint_rename_item",
        "sharepoint_move_item",
        "sharepoint_copy_item",
        "sharepoint_delete_item",
        "sharepoint_create_share_link",
        "sharepoint_invite",
        "sharepoint_create_list_item",
        "sharepoint_update_list_item",
        "sharepoint_delete_list_item",
        "teams_send_chat_message",
        "teams_send_channel_message",
        "teams_send_chat_message_with_files",
        "teams_send_channel_message_with_files",
        "teams_send_to_self",
        "teams_react_to_message",
        "teams_edit_message",
        "teams_delete_message",
        "teams_create_meeting",
        "teams_update_meeting",
        "teams_delete_meeting",
        "teams_create_chat",
        "teams_add_chat_member",
        "teams_remove_chat_member",
        "teams_rename_chat",
    }
)


class TestTheToolsThisServerAdvertises:
    async def test_every_tool_is_listed_and_none_asks_for_a_client(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())

        assert set(tools) == {
            "get_me",
            "teams_list_chats",
            "teams_list_chat_messages",
            "teams_list_chat_members",
            "teams_list_my_teams",
            "teams_list_channels",
            "teams_browse_channel",
            "teams_list_message_replies",
            "teams_search_messages",
            "teams_read_message",
            "teams_list_meeting_transcripts",
            "teams_read_transcript",
            "teams_list_meeting_recordings",
        }
        for tool in tools.values():
            arguments = _properties(tool.input_schema)
            assert "client" not in arguments
            assert "ctx" not in arguments

    async def test_get_me_takes_no_arguments(self, mcp_client: Client[FastMCPTransport]) -> None:
        tools = _named(await mcp_client.list_tools())

        assert _properties(tools["get_me"].input_schema) == {}
        assert tools["get_me"].input_schema.get("required", []) == []

    async def test_every_title_but_get_me_names_the_service_its_tool_belongs_to(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        services = {
            "outlook": "Outlook",
            "teams": "Teams",
            "onenote": "OneNote",
            "sharepoint": "SharePoint",
        }
        tools = _named(await every_tool.list_tools())

        assert tools["get_me"].title == "Get My Profile"
        for name, tool in tools.items():
            if name != "get_me":
                assert (tool.title or "").startswith(f"{services[name.split('_')[0]]}: "), name

    async def test_teams_list_chats_bounds_its_limit_where_graph_bounds_it(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        limit = _object(_properties(tools["teams_list_chats"].input_schema)["limit"])

        assert limit["type"] == "integer", "not `number`: a fractional page size is meaningless"
        assert (limit["minimum"], limit["maximum"], limit["default"]) == (1, 50, 25)

    async def test_every_window_on_the_surface_admits_the_same_two_shapes(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())
        both_shapes = [
            {"type": "string", "format": "date"},
            {"type": "string", "format": "date-time"},
        ]

        for tool, bounds in _WINDOWED_TOOLS.items():
            properties = _properties(tools[tool].input_schema)
            for bound in bounds:
                assert _optional_types(properties[bound]) == both_shapes, f"{tool}.{bound}"

    async def test_no_tool_carries_a_date_argument_the_window_survey_does_not_know_about(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())
        recorded = {
            f"{tool}.{bound}" for tool, bounds in _WINDOWED_TOOLS.items() for bound in bounds
        }

        found: set[str] = set()
        for tool in tools.values():
            for name, schema in _properties(tool.input_schema).items():
                branches = _object(schema).get("anyOf", [schema])
                formats = {
                    _object(branch).get("format") for branch in cast("Sequence[object]", branches)
                }
                if formats & {"date", "date-time"}:
                    found.add(f"{tool.name}.{name}")

        assert found == recorded | _ONE_DAY_OR_MOMENT_NOT_A_WINDOW, (
            "a date-shaped argument is either a search window — record it in `_WINDOWED_TOOLS`, "
            + "where the test above holds it to both shapes — or it is not a window at all, in "
            + "which case add it to `_ONE_DAY_OR_MOMENT_NOT_A_WINDOW`. Unaccounted for: "
            + f"{sorted(found - recorded - _ONE_DAY_OR_MOMENT_NOT_A_WINDOW)}"
        )

    async def test_no_tool_that_takes_a_mailbox_claims_only_the_users_own(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())

        overclaimed = sorted(
            name
            for name, tool in tools.items()
            if "mailbox" in _properties(tool.input_schema)
            and "own mailbox" in (tool.description or "")
            and "`mailbox`" not in (tool.description or "")
        )

        assert overclaimed == [], (
            "these tools take `mailbox`, but their description names only the signed-in "
            + f"user's own mailbox: {overclaimed}"
        )

    async def test_every_tool_declares_its_result_shape(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())

        assert set(_properties(tools["get_me"].output_schema)) == {
            "user_id",
            "display_name",
            "given_name",
            "surname",
            "email",
            "user_principal_name",
            "job_title",
            "office_location",
            "business_phones",
            "mobile_phone",
            "preferred_language",
        }
        assert set(_properties(tools["teams_list_chats"].output_schema)) == {"chats", "capped"}
        assert set(_properties(tools["teams_list_chat_messages"].output_schema)) == {
            "messages",
            "more_messages",
        }
        assert set(_properties(tools["teams_list_chat_members"].output_schema)) == {
            "members",
            "more_members",
        }
        assert set(_properties(tools["teams_list_my_teams"].output_schema)) == {"teams"}
        assert set(_properties(tools["teams_list_channels"].output_schema)) == {"channels"}
        assert set(_properties(tools["teams_browse_channel"].output_schema)) == {
            "messages",
            "more_posts_in_channel",
            "posts_cut_to_limit",
            "next_page_token",
        }
        assert set(_properties(tools["teams_list_message_replies"].output_schema)) == {
            "messages",
            "more_replies",
        }
        assert set(_properties(tools["teams_search_messages"].output_schema)) == {
            "messages",
            "next_offset",
        }
        assert set(_properties(tools["teams_read_message"].output_schema)) == {
            "uri",
            "title",
            "message_id",
            "chat_id",
            "team_id",
            "channel_id",
            "sender",
            "body",
            "body_is_plain_text",
            "event",
            "recording",
            "created_at",
            "last_edited_at",
            "deleted_at",
            "reply_to_id",
            "subject",
            "importance",
            "web_url",
            "mentions",
            "attachments",
            "reactions",
        }
        assert set(_properties(tools["teams_list_meeting_transcripts"].output_schema)) == {
            "status",
            "meeting_id",
            "subject",
            "meeting_type",
            "started_at",
            "ended_at",
            "transcripts",
            "scan_incomplete",
        }
        assert set(_properties(tools["teams_read_transcript"].output_schema)) == {
            "uri",
            "meeting_id",
            "transcript_id",
            "speaker_attribution",
            "turns",
            "next_offset",
        }
        assert set(_properties(tools["teams_list_meeting_recordings"].output_schema)) == {
            "status",
            "meeting_id",
            "subject",
            "meeting_type",
            "started_at",
            "ended_at",
            "recordings",
            "scan_incomplete",
        }

    async def test_every_tool_response_field_is_described(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _with_a_result_shape(_named(await every_tool.list_tools()))
        published = {
            path: field
            for name, tool in tools.items()
            for path, field in _fields(tool.output_schema, name).items()
        }

        assert "teams_list_chats.chats[].members[].email" in published

        undescribed = sorted(
            path for path, field in published.items() if not _object(field).get("description")
        )
        assert undescribed == [], "a model is handed these values with nothing to say what they are"

    async def test_the_whole_surface_speaks_one_language(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())

        for name in tools:
            assert re.fullmatch(r"[a-z]+(_[a-z]+)+", name), f"{name} is not verb_noun"
        for name, tool in _with_a_result_shape(tools).items():
            for field in _properties(tool.output_schema):
                assert re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*", field), f"{field} is not snake"
            assert "truncated" not in _properties(tool.output_schema), name
        for name in ("teams_search_messages", "teams_read_transcript"):
            assert "next_offset" in _properties(tools[name].output_schema), name
        for name, flag in (
            ("teams_browse_channel", "include_window_completeness"),
            ("teams_list_meeting_transcripts", "include_scan_completeness"),
            ("teams_list_meeting_recordings", "include_scan_completeness"),
            ("teams_search_messages", "include_body"),
        ):
            asked_for = _object(_properties(tools[name].input_schema)[flag])
            assert asked_for["default"] is False, f"{name} would report completeness unasked"

    async def test_teams_search_messages_types_the_parameters_graph_is_fussy_about(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        properties = _properties(tools["teams_search_messages"].input_schema)

        assert _optional_type(properties["mentions"]) == {"type": "string", "format": "uuid"}
        for bound in ("sent_after", "sent_before"):
            assert _optional_types(properties[bound]) == [
                {"type": "string", "format": "date"},
                {"type": "string", "format": "date-time"},
            ], bound

    async def test_teams_search_messages_puts_no_ceiling_on_its_page(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        properties = _properties(tools["teams_search_messages"].input_schema)
        size = _object(properties["size"])
        offset = _object(properties["offset"])

        assert (size["type"], size["minimum"], size["default"]) == ("integer", 1, 25)
        assert "maximum" not in size
        assert (offset["type"], offset["minimum"], offset["default"]) == ("integer", 0, 0)
        assert "maximum" not in offset, (
            "Microsoft documents no offset ceiling for message search; inventing one would refuse "
            + "a page Graph would have served"
        )

    async def test_the_sender_shape_is_described_once_and_used_by_every_message_tool(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        taught = {name: _sender_schema(tools[name].output_schema) for name in _MESSAGE_TOOLS}

        fields = [_properties(taught[name]) for name in _MESSAGE_TOOLS]
        assert all(field == fields[0] for field in fields), (
            "every tool that reports a sender must describe its fields identically — they are one "
            + "type in shared/teams/messages.py, and a model reads them as one server"
        )

    async def test_teams_read_message_takes_exactly_one_required_handle(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        schema = tools["teams_read_message"].input_schema

        assert set(_properties(schema)) == {"uri"}
        assert schema.get("required") == ["uri"]

    async def test_teams_read_message_names_the_tools_that_mint_its_handle(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        uri = _object(_properties(tools["teams_read_message"].input_schema)["uri"])
        described = cast("str", uri["description"])

        assert "teams_search_messages" in described
        assert "teams_browse_channel" in described
        assert "teams_list_message_replies" in described
        assert "teams_list_chat_messages" in described

    async def test_teams_read_transcript_takes_a_handle_and_a_window_and_names_its_one_shape(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        schema = tools["teams_read_transcript"].input_schema
        description = tools["teams_read_transcript"].description
        handle = str(_object(_properties(schema)["uri"])["description"])
        assert description is not None

        assert set(_properties(schema)) == {
            "uri",
            "offset",
            "limit",
            "from_seconds",
            "to_seconds",
            "speaker",
        }
        assert schema.get("required") == ["uri"]
        assert "teams:///transcripts/{meeting_id}/{transcript_id}" in handle
        assert "teams_list_meeting_transcripts" in handle, "the one tool that mints this shape"
        assert "`meeting_uri` is not valid here" in handle, "the handle a model reaches for"
        assert "teams_list_meeting_transcripts" in description
        assert "teams_read_message" in description, "the two readers must not be confusable"
        assert "`meeting_uri` is not valid for either" in description

    async def test_teams_read_transcript_narrows_by_seconds_and_by_speaker_in_its_own_schema(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        properties = _properties(tools["teams_read_transcript"].input_schema)

        for bound in ("from_seconds", "to_seconds"):
            assert _optional_type(properties[bound])["type"] == "number", bound
        assert _optional_type(properties["speaker"])["type"] == "string"
        for name in ("from_seconds", "to_seconds", "speaker"):
            assert _object(properties[name]).get("description"), f"{name} is undescribed"

    async def test_teams_browse_channel_needs_both_ids_and_bounds_its_page_where_graph_does(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        schema = tools["teams_browse_channel"].input_schema
        limit = _object(_properties(schema)["limit"])

        assert set(_properties(schema)) == {
            "team_id",
            "channel_id",
            "limit",
            "include_window_completeness",
            "page_token",
        }
        assert schema.get("required") == ["team_id", "channel_id"]
        assert (limit["type"], limit["minimum"], limit["maximum"], limit["default"]) == (
            "integer",
            1,
            50,
            20,
        )

    async def test_teams_browse_channel_says_what_the_order_actually_is(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        description = tools["teams_browse_channel"].description
        assert description is not None

        assert "ordered by reply activity" in description
        assert "at most 50 posts" in description
        assert "pass the token unchanged as `page_token`" in description

    async def test_teams_browse_channel_caps_the_pages_of_a_period_read(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        description = tools["teams_browse_channel"].description

        assert "one request a second, across the whole tenant" in (description or "")
        assert "Read at most five pages" in (description or "")
        assert "read pages until `next_page_token` is null" in (description or "")
        assert "still set after five pages" in (description or "")

    async def test_the_mail_tools_say_how_to_read_and_keep_a_stored_bcc(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())
        update = tools["outlook_update_draft"]
        bcc = _object(_properties(update.input_schema)["bcc"])

        assert "first read the draft with outlook_read_mail" in (update.description or "")
        assert "read the draft with outlook_read_mail and send the full list" in str(
            bcc["description"]
        )

    async def test_teams_browse_channel_says_it_is_one_call(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        description = tools["teams_browse_channel"].description
        assert description is not None

        assert "in one call" in description

    async def test_teams_list_meeting_transcripts_names_its_four_answers_and_their_remedies(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        description = tools["teams_list_meeting_transcripts"].description
        status = _object(
            _properties(tools["teams_list_meeting_transcripts"].output_schema)["status"]
        )
        meeting_type = _object(
            _properties(tools["teams_list_meeting_transcripts"].output_schema)["meeting_type"]
        )
        assert description is not None
        taught = str(status.get("description"))
        rendered = description + taught

        for value in (
            "available",
            "not_ready",
            "not_transcribed",
            "meeting_not_found",
        ):
            assert f"`{value}`" in taught, value
        for value in ("not_ready", "not_transcribed"):
            assert f"`{value}`" in description, f"{value} decides whether to call this tool at all"
        assert "`not_ready` means wait" in description
        not_ready_bullet = (
            "`not_ready` — nothing is there yet, and more can still arrive. Wait, then call "
            + "again later. This is not the same as no transcript."
        )
        assert not_ready_bullet in taught, (
            "the wait and its negative, on the bullet for the status they are about"
        )
        assert "A retry does not change this" in taught, "and the one that means stop says so"
        assert "no availability SLA" in rendered, "the inference has to be admitted as one"
        assert "started_at" in str(meeting_type["description"])

    async def test_teams_list_meeting_transcripts_takes_a_meeting_handle_and_a_pairing_id(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        schema = tools["teams_list_meeting_transcripts"].input_schema
        properties = _properties(schema)
        limit = _object(properties["limit"])

        assert set(properties) == {
            "meeting_uri",
            "content_correlation_id",
            "limit",
            "include_scan_completeness",
        }
        assert schema.get("required") == ["meeting_uri"]
        assert (limit["type"], limit["minimum"], limit["default"]) == ("integer", 1, 20)
        assert "maximum" not in limit
        assert _object(properties["include_scan_completeness"])["default"] is False, (
            "the completeness of the scan is opt-in: a client that does not want it never sees it"
        )

    async def test_teams_list_meeting_transcripts_says_the_verdict_is_about_the_meeting(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        status = _object(
            _properties(tools["teams_list_meeting_transcripts"].output_schema)["status"]
        )
        taught = str(status["description"])

        assert "never reports `not_ready` for a meeting that demonstrably ended" in taught
        assert "however far in the future a recurring series runs" in taught, (
            "the series' own end date is what the verdict must not be read off"
        )

    async def test_teams_list_meeting_recordings_takes_the_same_handle_and_nothing_more(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        schema = tools["teams_list_meeting_recordings"].input_schema
        properties = _properties(schema)
        limit = _object(properties["limit"])

        assert set(properties) == {
            "meeting_uri",
            "limit",
            "include_scan_completeness",
        }
        assert schema.get("required") == ["meeting_uri"]
        assert (limit["type"], limit["minimum"], limit["default"]) == ("integer", 1, 20)
        assert "maximum" not in limit
        assert _object(properties["include_scan_completeness"])["default"] is False

    async def test_the_two_meeting_listers_answer_in_the_same_shape(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        transcripts_schema = set(_properties(tools["teams_list_meeting_transcripts"].output_schema))
        recordings_schema = set(_properties(tools["teams_list_meeting_recordings"].output_schema))

        assert transcripts_schema - recordings_schema == {"transcripts"}
        assert recordings_schema - transcripts_schema == {"recordings"}

        transcripts_input = set(_properties(tools["teams_list_meeting_transcripts"].input_schema))
        recordings_input = set(_properties(tools["teams_list_meeting_recordings"].input_schema))
        assert recordings_input - transcripts_input == set(), (
            "a caller switching listers after a refusal must not have to drop an argument"
        )
        assert transcripts_input - recordings_input == {"content_correlation_id"}

    async def test_teams_list_meeting_recordings_promises_no_video_and_sends_content_elsewhere(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        description = tools["teams_list_meeting_recordings"].description
        assert description is not None
        rendered = description + json.dumps(tools["teams_list_meeting_recordings"].output_schema)

        assert "This tool returns no video." in description
        assert "teams_list_meeting_transcripts" in description, (
            "where a question about content goes"
        )
        assert "content_correlation_id" in rendered, "and how to get to the right transcript"

    async def test_teams_list_meeting_recordings_relays_the_organiser_only_rule(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        description = tools["teams_list_meeting_recordings"].description
        assert description is not None
        rendered = description + json.dumps(tools["teams_list_meeting_recordings"].output_schema)

        assert "Meeting participants don't have permission to download meeting recordings" in (
            rendered
        )
        assert "unless an admin unblocks them" in rendered
        assert "An `organizer_only` recording exists but is out of reach" in description
        assert "This is not a missing recording" in rendered
        assert "organizer_user_id" in rendered, "who to ask for it"
        assert "you_are_the_organizer" in rendered and "organizer_only" in rendered
        assert "Meeting participants don't have permission" in json.dumps(
            tools["teams_list_meeting_recordings"].output_schema
        ), "the constraint belongs where the result is read, not only in the tool's prose"

    async def test_teams_list_meeting_recordings_names_its_four_answers_and_their_remedies(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        description = tools["teams_list_meeting_recordings"].description
        status = _object(
            _properties(tools["teams_list_meeting_recordings"].output_schema)["status"]
        )
        assert description is not None
        taught = str(status.get("description"))
        rendered = description + json.dumps(tools["teams_list_meeting_recordings"].output_schema)

        for value in (
            "available",
            "not_ready",
            "not_recorded",
            "meeting_not_found",
        ):
            assert f"`{value}`" in taught, value
        assert "`not_ready` means wait" in description
        assert "Wait, then call again" in taught
        assert "not the same as `not_recorded`" in taught
        assert "A retry does not help" in taught
        assert "no availability SLA" in taught, "the inference has to be admitted as one"
        assert "recurring" in rendered and "started_at" in rendered
        assert "publishes no duration field" in rendered, "the duration is derived, and says so"

    async def test_both_meeting_listers_teach_the_same_status_vocabulary(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        shared = {"available", "not_ready", "meeting_not_found"}
        statuses = {
            name: str(_object(_properties(tools[name].output_schema)["status"]).get("description"))
            for name in ("teams_list_meeting_transcripts", "teams_list_meeting_recordings")
        }

        for name, rendered in statuses.items():
            for value in shared:
                assert f"`{value}`" in rendered, f"{name} does not name {value}"
        assert "`not_transcribed`" in statuses["teams_list_meeting_transcripts"]
        assert "`not_recorded`" in statuses["teams_list_meeting_recordings"]
        assert "`not_recorded`" not in statuses["teams_list_meeting_transcripts"]
        assert "`not_transcribed`" not in statuses["teams_list_meeting_recordings"]

    @pytest.mark.parametrize(
        ("tool", "collection"),
        [
            ("teams_list_meeting_transcripts", "transcripts"),
            ("teams_list_meeting_recordings", "recordings"),
        ],
        ids=["transcripts", "recordings"],
    )
    async def test_neither_lister_promises_the_newest_past_its_scan_cap(
        self, mcp_client: Client[FastMCPTransport], tool: str, collection: str
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        limit = _object(_properties(tools[tool].input_schema)["limit"])
        listed = _object(_properties(tools[tool].output_schema)[collection])
        rendered = str(limit.get("description")) + str(listed.get("description"))

        assert str(meetings.MAX_ARTIFACT_SCAN) in rendered, "the cap is named where it binds"
        assert "so asking for 3 gives the 3 latest" not in rendered, (
            "the overstatement: past the cap those 3 are the newest of what was read"
        )

    async def test_the_transcript_switch_sends_a_refused_model_to_the_recordings_lister(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        recordings_description = tools["teams_list_meeting_recordings"].description
        transcripts_description = tools["teams_list_meeting_transcripts"].description
        assert recordings_description is not None and transcripts_description is not None

        assert (
            "When this tool refuses access, teams_list_meeting_recordings can succeed instead"
            in transcripts_description
        )
        assert "teams_list_meeting_transcripts reports the words instead" in recordings_description
        assert "refus" not in recordings_description, (
            "a model reading this one has already chosen recordings; a fallback here is noise"
        )

    async def test_no_description_names_a_tool_this_server_does_not_advertise(
        self, mcp_client: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await mcp_client.list_tools())
        advertised = set(tools)
        mentioned: set[str] = set()

        for name, tool in tools.items():
            described = " ".join(
                [
                    tool.description or "",
                    *_described(tool.input_schema),
                    *_described(tool.output_schema),
                ]
            )
            named = set(_TOOL_MENTION.findall(_GUARDED_MENTION.sub("", described)))
            mentioned |= named
            assert not named - advertised, (
                f"{name} tells a model about {sorted(named - advertised)}, which this server does "
                + "not advertise — cut the reference, or land the tool in the same PR"
            )

        assert len(mentioned) > 1, (
            f"nothing names another tool any more, so this proves nothing: {mentioned}"
        )

    def test_only_a_mention_behind_the_deployment_guard_is_let_through(self) -> None:
        guarded = "If this deployment exposes outlook_find_recipient, that tool finds an address."
        unguarded = f"{guarded} outlook_find_recipient also needs a name."

        assert not _TOOL_MENTION.findall(_GUARDED_MENTION.sub("", guarded))
        assert _TOOL_MENTION.findall(_GUARDED_MENTION.sub("", unguarded)) == [
            "outlook_find_recipient"
        ]

    async def test_outlook_create_mail_rule_tells_a_model_to_ask_when_no_condition_is_given(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tool = _named(await every_tool.list_tools())["outlook_create_mail_rule"]
        conditions = str(_object(_properties(tool.input_schema)["conditions"])["description"])

        assert "ask the user before you call this tool" in (tool.description or "")
        assert "If the user gave no condition, ask the user for one" in conditions

    async def test_the_meeting_tools_say_how_a_calendar_event_becomes_a_meeting_handle(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())

        for name in ("teams_list_meeting_transcripts", "teams_list_meeting_recordings"):
            meeting_uri = _object(_properties(tools[name].input_schema)["meeting_uri"])
            assert "a letter or a digit, also `/`, `:`, `?` and `%`" in str(
                meeting_uri["description"]
            ), name

    async def test_the_event_tools_say_which_one_writes_to_a_second_calendar_of_the_user(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())
        on_behalf = tools["outlook_create_event_on_behalf"]
        calendar_ref = _object(_properties(on_behalf.input_schema)["calendar_ref"])

        assert "a second calendar of the user" in (on_behalf.description or "")
        assert "`is_mine` and `can_edit` are both true" in str(calendar_ref["description"])
        assert "and for a second calendar of the user" in (
            tools["outlook_create_event"].description or ""
        )

    async def test_the_mail_tools_say_that_uri_is_the_handle_and_folder_id_is_not(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())

        for name in ("outlook_move_mail", "outlook_mark_mail"):
            message_refs = _object(_properties(tools[name].input_schema)["message_refs"])
            assert "Never pass a `folder_id` or a `web_link`" in str(message_refs["description"]), (
                name
            )
        assert any(
            "`folder_id` and `web_link` are not message handles" in text
            for text in _described(tools["outlook_list_mail"].output_schema)
        )

    async def test_outlook_set_automatic_reply_says_what_an_unset_value_and_a_bare_end_mean(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tool = _named(await every_tool.list_tools())["outlook_set_automatic_reply"]
        audience = _object(_properties(tool.input_schema)["external_audience"])

        assert "set `end` to 00:00 on Saturday" in (tool.description or "")
        assert "keeps the stored value" in (tool.description or "")
        assert "With no stored value, it is `none`" in str(audience["description"])

    async def test_the_sharepoint_tools_say_where_a_destination_folder_comes_from(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())

        assert "call sharepoint_list_drives with the web address of the site" in (
            tools["sharepoint_copy_item"].description or ""
        )

    async def test_every_description_that_spells_a_group_handle_spells_a_site_handle_too(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        group_spelling = "onenote:///groups/{group}/"
        site_spelling = "onenote:///sites/{site}/"
        tools = _named(await every_tool.list_tools())
        checked = 0

        for name, tool in tools.items():
            for described in (
                tool.description or "",
                *_described(tool.input_schema),
                *_described(tool.output_schema),
            ):
                if group_spelling in described:
                    checked += 1
                    assert site_spelling in described, (
                        f"{name} spells a group handle and not a site handle: {described[:80]}"
                    )

        assert checked > 1, "no description spells a group handle any more, so this proves nothing"

    def test_every_onenote_not_a_handle_text_spells_the_group_and_site_handles(self) -> None:
        not_a_handle = re.compile(r"^_NOT_AN?_\w*HANDLE$")
        checked = 0

        for found in pkgutil.iter_modules(tool_package.__path__):
            if not found.name.startswith("onenote_"):
                continue
            module = importlib.import_module(f"{tool_package.__name__}.{found.name}")
            texts = cast("Mapping[str, object]", vars(module))
            for constant, text in texts.items():
                if not_a_handle.match(constant) and isinstance(text, str):
                    checked += 1
                    assert "onenote:///groups/{group}/" in text, (
                        f"{found.name}.{constant} does not spell a group handle"
                    )
                    assert "onenote:///sites/{site}/" in text, (
                        f"{found.name}.{constant} does not spell a site handle"
                    )

        assert checked >= 18, f"only {checked} onenote not-a-handle texts remain to compare"

    async def test_no_published_description_names_a_draft_handle(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())

        for name, tool in tools.items():
            for described in (
                tool.description or "",
                *_described(tool.input_schema),
                *_described(tool.output_schema),
            ):
                assert "outlook:///drafts" not in described, f"{name} spells a drafts handle"
                assert "draft handle" not in described.casefold(), f"{name} names a draft handle"

    def test_no_refusal_text_names_a_draft_handle(self) -> None:
        checked = 0

        for found in pkgutil.iter_modules(tool_package.__path__):
            if not found.name.startswith("outlook_"):
                continue
            module = importlib.import_module(f"{tool_package.__name__}.{found.name}")
            texts = cast("Mapping[str, object]", vars(module))
            for constant, text in texts.items():
                if constant.startswith("_") and isinstance(text, str):
                    checked += 1
                    assert "outlook:///drafts" not in text, f"{found.name}.{constant} spells one"
                    assert "draft handle" not in text.casefold(), (
                        f"{found.name}.{constant} names a draft handle"
                    )

        assert checked > 100, f"only {checked} outlook text constants were compared"

    async def test_only_the_tools_written_down_here_change_anything(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())
        writes = {
            name
            for name, tool in tools.items()
            if tool.annotations is not None and tool.annotations.read_only_hint is not True
        }

        assert writes == WRITE_TOOLS, (
            f"the write surface is {sorted(writes)} and this file says {sorted(WRITE_TOOLS)} — "
            + "add the tool here in the commit that gives it a write annotation"
        )

    async def test_every_tool_says_which_kind_it_is(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())

        assert tools, "no tools are advertised, so the write surface proves nothing"
        for name, tool in tools.items():
            assert tool.annotations is not None, f"{name} carries no annotations"
            assert tool.annotations.read_only_hint is not None, (
                f"{name} says neither read nor write"
            )

    async def test_a_write_tool_says_whether_it_can_destroy(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())

        for name in WRITE_TOOLS:
            annotations = tools[name].annotations
            assert annotations is not None
            assert annotations.destructive_hint is not None, f"{name} does not say"
            assert annotations.idempotent_hint is not None, f"{name} does not say"

    async def test_every_input_schema_is_a_plain_object_at_its_root(
        self, every_tool: Client[FastMCPTransport]
    ) -> None:
        tools = _named(await every_tool.list_tools())
        refused_at_root = {"anyOf", "oneOf", "allOf", "not", "enum", "const"}

        offenders = {
            name: sorted(refused_at_root & set(tool.input_schema))
            or f"type={tool.input_schema.get('type')!r}"
            for name, tool in tools.items()
            if tool.input_schema.get("type") != "object" or refused_at_root & set(tool.input_schema)
        }

        assert set(tools) == set(TOOL_NAMES)
        assert offenders == {}, (
            "If the parameters root of one tool is not a plain object, Azure OpenAI rejects the "
            + f"whole tool list and every chat fails: {offenders}"
        )


class TestCallingThem:
    async def test_get_me_calls_graph_with_the_exchanged_token(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        route = graph.get("/me").mock(return_value=httpx.Response(200, json=_ME))

        result = await mcp_client.call_tool("get_me", {})

        assert _structured(result)["email"] == "ada@example.invalid"
        assert route.calls.last.request.headers["authorization"] == f"Bearer {OBO_TOKEN}"
        assert obo.requested_scopes == [("https://graph.microsoft.com/User.Read",)]

    async def test_teams_list_chats_returns_a_structured_page(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        graph.get("/me/chats").mock(return_value=httpx.Response(200, json=_CHATS))

        result = await mcp_client.call_tool("teams_list_chats", {"limit": 5})

        body = _structured(result)
        assert "truncated" not in body, "a window says whether it may have more by being full"
        listed = cast("Sequence[Mapping[str, object]]", body["chats"])
        assert [chat["chat_id"] for chat in listed] == ["19:release@thread.v2"]
        assert listed[0]["last_message_at"] == "2026-02-11T09:15:22.310000Z"
        assert obo.requested_scopes == [("https://graph.microsoft.com/Chat.Read",)]

    async def test_teams_list_my_teams_sends_no_query_and_spends_only_its_own_permission(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        route = graph.get("/me/joinedTeams").mock(return_value=httpx.Response(200, json=_TEAMS))

        listed = _structured(await mcp_client.call_tool("teams_list_my_teams", {}))

        assert "truncated" not in listed, "a window says whether it may have more by being full"
        found = cast("Sequence[Mapping[str, object]]", listed["teams"])
        assert [team["team_id"] for team in found] == [_TEAM_ID]
        assert [team["is_archived"] for team in found] == [False]
        assert not route.calls.last.request.url.params
        assert route.calls.last.request.headers["authorization"] == f"Bearer {OBO_TOKEN}"
        assert obo.requested_scopes == [("https://graph.microsoft.com/Team.ReadBasic.All",)]

    async def test_a_model_walks_from_its_teams_to_a_reply_it_can_read(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        teams = graph.get("/me/joinedTeams").mock(return_value=httpx.Response(200, json=_TEAMS))
        listing = graph.get(_CHANNELS_PATH).mock(return_value=httpx.Response(200, json=_CHANNELS))
        posts = graph.get(_CHANNEL_MESSAGES_PATH).mock(
            return_value=httpx.Response(200, json=_CHANNEL_POSTS)
        )
        read = graph.get(_REPLY_PATH).mock(return_value=httpx.Response(200, json=_REPLY))

        listed = _structured(await mcp_client.call_tool("teams_list_my_teams", {}))
        found = cast("Sequence[Mapping[str, object]]", listed["teams"])
        team_id = found[0]["team_id"]
        channels = _structured(
            await mcp_client.call_tool("teams_list_channels", {"team_id": team_id})
        )
        in_team = cast("Sequence[Mapping[str, object]]", channels["channels"])
        channel_id = in_team[0]["channel_id"]
        browsed = _structured(
            await mcp_client.call_tool(
                "teams_browse_channel", {"team_id": team_id, "channel_id": channel_id}
            )
        )
        messages = cast("Sequence[Mapping[str, object]]", browsed["messages"])
        result = _structured(
            await mcp_client.call_tool("teams_read_message", {"uri": messages[1]["uri"]})
        )

        assert (team_id, channel_id) == (_TEAM_ID, _CHANNEL_ID)
        assert in_team[0]["display_name"] == "General"
        assert in_team[0]["membership_type"] == "standard"
        assert all(route.called for route in (teams, listing, posts, read))
        assert [message["message_id"] for message in messages] == [_ROOT_POST_ID, _REPLY_ID]
        assert messages[0]["body"] == "<div><p>Release plan for Friday</p></div>", (
            "browsing returns the whole post"
        )
        assert messages[1]["reply_to_id"] == _ROOT_POST_ID
        assert messages[1]["uri"] == _REPLY_URI
        assert result["body"] == "agreed, Friday works"
        assert result["uri"] == _REPLY_URI
        assert read.calls.last.request.headers["authorization"] == f"Bearer {OBO_TOKEN}"
        assert obo.requested_scopes == [
            ("https://graph.microsoft.com/Team.ReadBasic.All",),
            ("https://graph.microsoft.com/Channel.ReadBasic.All",),
            ("https://graph.microsoft.com/ChannelMessage.Read.All",),
            (
                "https://graph.microsoft.com/Chat.Read",
                "https://graph.microsoft.com/ChannelMessage.Read.All",
            ),
        ], "each tool exchanges a token for the permissions its own request needs"

    @pytest.mark.usefixtures("obo")
    async def test_the_same_channel_page_answers_differently_with_and_without_microsofts_cursor(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        posts = {"value": [{**_CHANNEL_POSTS["value"][0], "replies": []}]}
        with_more = {
            **posts,
            "@odata.nextLink": f"{GRAPH_V1}{_CHANNEL_MESSAGES_PATH}?$skiptoken=synthetic",
        }
        route = graph.get(_CHANNEL_MESSAGES_PATH).mock(
            return_value=httpx.Response(200, json=with_more)
        )
        ids = {"team_id": _TEAM_ID, "channel_id": _CHANNEL_ID}

        unasked = _structured(await mcp_client.call_tool("teams_browse_channel", ids))
        told = _structured(
            await mcp_client.call_tool(
                "teams_browse_channel", {**ids, "include_window_completeness": True}
            )
        )
        route.mock(return_value=httpx.Response(200, json=posts))
        whole = _structured(
            await mcp_client.call_tool(
                "teams_browse_channel", {**ids, "include_window_completeness": True}
            )
        )

        assert unasked["more_posts_in_channel"] is None, "null unless a caller asks"
        assert unasked["posts_cut_to_limit"] is None
        assert told["more_posts_in_channel"] is True, "Microsoft's own cursor, read as it came"
        assert whole["more_posts_in_channel"] is False, "the same page, its cursor taken off"
        assert told["posts_cut_to_limit"] is False, "the window closed over nothing Microsoft sent"
        assert told["messages"] == unasked["messages"] == whole["messages"], (
            "asking about completeness changes what is reported and never what was read"
        )
        assert route.call_count == 3, (
            "one request per call, and the cursor followed only when a caller passes it"
        )

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize("token", ["a%2Bb%3D", "a+b%3D", "a%20b"])
    async def test_a_channel_is_read_page_by_page_with_the_link_of_the_page_before(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        token: str,
    ) -> None:
        link = f"{GRAPH_V1}{_CHANNEL_MESSAGES_PATH}?$expand=replies&$top=1&$skiptoken={token}"
        route = graph.get(_CHANNEL_MESSAGES_PATH).mock(
            side_effect=[
                httpx.Response(200, json={**_CHANNEL_POSTS, "@odata.nextLink": link}),
                httpx.Response(200, json=_CHANNEL_POSTS),
            ]
        )
        ids = {"team_id": _TEAM_ID, "channel_id": _CHANNEL_ID, "limit": 1}

        first = _structured(await mcp_client.call_tool("teams_browse_channel", ids))
        assert "$skiptoken" not in route.calls.last.request.url.params
        last = _structured(
            await mcp_client.call_tool(
                "teams_browse_channel", {**ids, "page_token": first["next_page_token"]}
            )
        )

        assert first["next_page_token"] == link
        assert last["next_page_token"] is None
        assert str(route.calls.last.request.url) == link, "the link goes back as Microsoft sent it"

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize(
        "link",
        [
            "https://evil.example/v1.0/teams/T/channels/C/messages?$skiptoken=x",
            f"{GRAPH_V1}/teams/{_TEAM_ID}/channels/19:other@thread.tacv2/messages?$skiptoken=x",
            f"{GRAPH_V1}/me/messages?$skiptoken=x",
            "x",
            f"{GRAPH_V1}/teams/{_TEAM_ID}/channels/{_CHANNEL_ID}/messages\n?$skiptoken=x",
            f"http://graph.microsoft.com/v1.0/teams/{_TEAM_ID}/channels/{_CHANNEL_ID}/messages",
            f"https://graph.microsoft.com/beta/teams/{_TEAM_ID}/channels/{_CHANNEL_ID}/messages?$skiptoken=x",
            f"https://graph.microsoft.com@evil.example/v1.0/teams/{_TEAM_ID}/channels/{_CHANNEL_ID}/messages?$skiptoken=x",
            f"{GRAPH_V1}/teams/{_TEAM_ID}/channels/{_CHANNEL_ID}/messages/?$skiptoken=x",
        ],
    )
    async def test_a_channel_page_link_that_is_not_of_this_channel_is_refused(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        link: str,
    ) -> None:
        route = graph.route().mock(return_value=httpx.Response(200, json=_CHANNEL_POSTS))

        with pytest.raises(ToolError, match="not the `next_page_token`"):
            _ = await mcp_client.call_tool(
                "teams_browse_channel",
                {"team_id": _TEAM_ID, "channel_id": _CHANNEL_ID, "page_token": link},
            )

        assert route.call_count == 0

    @pytest.mark.usefixtures("obo")
    async def test_a_collection_microsoft_never_ends_is_refused_in_eleven_requests(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        chats = graph.get("/me/chats").mock(
            return_value=httpx.Response(
                200, json={"value": [], "@odata.nextLink": f"{GRAPH_V1}/me/chats?$skiptoken=loop"}
            )
        )

        meeting = graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=_MEETING))
        listing = graph.get(_TRANSCRIPTS_PATH).mock(
            return_value=httpx.Response(
                200,
                json={
                    "value": [],
                    "@odata.nextLink": f"{GRAPH_V1}{_TRANSCRIPTS_PATH}?$skiptoken=loop",
                },
            )
        )

        listed = await mcp_client.call_tool("teams_list_chats", {}, raise_on_error=False)
        transcribed = await mcp_client.call_tool(
            "teams_list_meeting_transcripts", {"meeting_uri": _MEETING_URI}, raise_on_error=False
        )

        assert listed.is_error, "a walk that gave up must not answer short: a short answer is a cap"
        assert "pages in a row" in _error_text(listed), "and the count is what an operator needs"
        assert chats.call_count == 11, "the caller's own page and the run of empty ones followed"
        assert transcribed.is_error, (
            "and a transcript listing that answered short would report a meeting as never "
            "transcribed on the strength of a collection nobody reached the end of"
        )
        assert meeting.called
        assert listing.call_count == 11, (
            "the same eleven, whatever `max_scanned` this tool passes: an empty page spends no "
            "scan budget, so the two bounds are counted separately"
        )

    async def test_teams_search_messages_returns_hits_with_handles_and_no_invented_total(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        route = graph.post("/search/query").mock(return_value=httpx.Response(200, json=_SEARCH))

        result = await mcp_client.call_tool("teams_search_messages", {"query": "release"})

        body = _structured(result)
        assert body["next_offset"] is None, "the last page of results, and the whole of saying so"
        assert "truncated" not in body
        assert "total" not in body, "Graph's `total` is a page count for Teams, not a match count"
        found = cast("Sequence[Mapping[str, object]]", body["messages"])
        assert [message["uri"] for message in found] == [
            "teams:///chats/19%3Arelease%40thread.v2/messages/1770000000000"
        ]
        assert route.calls.last.request.headers["authorization"] == f"Bearer {OBO_TOKEN}"
        assert obo.requested_scopes == [
            (
                "https://graph.microsoft.com/Chat.Read",
                "https://graph.microsoft.com/ChannelMessage.Read.All",
            )
        ]

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize(
        "odata_type",
        [
            pytest.param("microsoft.graph.chatMessage", id="without-hash"),
            pytest.param("#microsoft.graph.chatMessage", id="with-hash"),
        ],
    )
    async def test_teams_search_messages_reads_a_hit_whatever_the_type_spelling(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        odata_type: str,
    ) -> None:
        link = "https://teams.microsoft.invalid/l/message/19:release@thread.v2/1770000000000"
        hit = {**_SEARCH_HIT_RESOURCE, "@odata.type": odata_type, "webLink": link}
        search = {
            "value": [
                {
                    "hitsContainers": [
                        {"hits": [{"hitId": "1", "rank": 1, "resource": hit}], "total": 1}
                    ]
                }
            ]
        }
        graph.post("/search/query").mock(return_value=httpx.Response(200, json=search))

        result = await mcp_client.call_tool("teams_search_messages", {"query": "release"})

        (message,) = cast("Sequence[Mapping[str, object]]", _structured(result)["messages"])
        assert message["uri"] == "teams:///chats/19%3Arelease%40thread.v2/messages/1770000000000"
        assert cast("Mapping[str, object]", message["sender"])["display_name"] == "Ada Lovelace"
        assert message["web_url"] == link

    async def test_a_handle_from_a_search_result_reads_the_message_behind_it(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        search = graph.post("/search/query").mock(return_value=httpx.Response(200, json=_SEARCH))
        read = graph.get(_MESSAGE_PATH).mock(return_value=httpx.Response(200, json=_MESSAGE))

        found = _structured(
            await mcp_client.call_tool("teams_search_messages", {"query": "release"})
        )
        hits = cast("Sequence[Mapping[str, object]]", found["messages"])
        uri = hits[0]["uri"]
        result = await mcp_client.call_tool("teams_read_message", {"uri": uri})

        assert search.called
        body = _structured(result)
        assert body["uri"] == _MESSAGE_URI == uri
        assert body["body"] == _MESSAGE_HTML
        assert body["body_is_plain_text"] is False
        assert body["event"] is None
        mentions = cast("Sequence[Mapping[str, object]]", body["mentions"])
        assert [mention["user_id"] for mention in mentions] == [
            "00000000-0000-4000-8000-000000000002"
        ]
        sender = cast("Mapping[str, object]", body["sender"])
        assert sender["display_name"] == "Ada Lovelace"
        assert read.calls.last.request.headers["authorization"] == f"Bearer {OBO_TOKEN}"
        assert obo.requested_scopes[-1] == (
            "https://graph.microsoft.com/Chat.Read",
            "https://graph.microsoft.com/ChannelMessage.Read.All",
        ), "the exchange happens before the handle is parsed, so it asks for both surfaces"

    @pytest.mark.usefixtures("obo")
    async def test_reading_a_system_event_says_what_happened_rather_than_nothing(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        _ = graph.get(_MESSAGE_PATH).mock(return_value=httpx.Response(200, json=_SYSTEM_MESSAGE))

        result = await mcp_client.call_tool("teams_read_message", {"uri": _MESSAGE_URI})

        body = _structured(result)
        assert body["event"] == "members joined"
        assert body["sender"] is None

    @pytest.mark.usefixtures("obo")
    async def test_a_saved_call_recording_event_returns_the_link_a_person_opens(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        event = _recording_event("success", _RECORDING_LINK)
        _ = graph.get(_MESSAGE_PATH).mock(return_value=httpx.Response(200, json=event))

        result = await mcp_client.call_tool("teams_read_message", {"uri": _MESSAGE_URI})

        body = _structured(result)
        assert body["event"] == "call recording"
        assert body["recording"] == {
            "url": _RECORDING_LINK,
            "display_name": "Weekly sync-20261124_101500-Meeting Recording.mp4",
        }
        assert len(graph.calls) == 1, "the server never opens the link"

    @pytest.mark.usefixtures("obo")
    async def test_a_saved_call_recording_event_is_named_by_its_recording(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        event = _recording_event("success", _RECORDING_LINK)
        _ = graph.get(_MESSAGE_PATH).mock(return_value=httpx.Response(200, json=event))

        result = await mcp_client.call_tool("teams_read_message", {"uri": _MESSAGE_URI})

        assert _structured(result)["title"] == "Weekly sync-20261124_101500-Meeting Recording.mp4"

    @pytest.mark.parametrize(
        ("status", "url"),
        [("initial", None), ("chunkFinished", ""), ("chunkFinished", _RECORDING_LINK)],
    )
    @pytest.mark.usefixtures("obo")
    async def test_an_unfinished_call_recording_event_returns_no_link(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        status: str,
        url: str | None,
    ) -> None:
        event = _recording_event(status, url)
        _ = graph.get(_MESSAGE_PATH).mock(return_value=httpx.Response(200, json=event))

        result = await mcp_client.call_tool("teams_read_message", {"uri": _MESSAGE_URI})

        body = _structured(result)
        assert body["event"] == "call recording"
        assert body["recording"] is None
        assert body["title"] == "call recording"

    @pytest.mark.usefixtures("obo")
    async def test_a_message_that_is_no_recording_event_has_no_recording(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        _ = graph.get(_MESSAGE_PATH).mock(return_value=httpx.Response(200, json=_SYSTEM_MESSAGE))

        result = await mcp_client.call_tool("teams_read_message", {"uri": _MESSAGE_URI})

        assert _structured(result)["recording"] is None

    @pytest.mark.usefixtures("obo")
    async def test_the_message_text_reaches_the_caller_and_no_log_or_span(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        caplog: pytest.LogCaptureFixture,
        recorded_spans: InMemorySpanExporter,
    ) -> None:
        secret = "acquisition-of-northwind-traders"
        payload = {**_MESSAGE, "body": {"contentType": "text", "content": secret}}
        _ = graph.get(_MESSAGE_PATH).mock(return_value=httpx.Response(200, json=payload))
        caplog.set_level(logging.DEBUG)

        result = await mcp_client.call_tool("teams_read_message", {"uri": _MESSAGE_URI})

        assert _structured(result)["body"] == secret, "the text has to have been returned"
        for record in caplog.records:
            assert secret not in _record_text(record), f"logged by {record.name}"
        spans = recorded_spans.get_finished_spans()
        assert spans, "nothing was traced, so the span half of this test asserts over an empty list"
        for span in spans:
            assert secret not in str(span.attributes), f"on span {span.name}"

    @pytest.mark.usefixtures("obo")
    async def test_a_channel_post_reaches_the_caller_and_no_log_or_span(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        caplog: pytest.LogCaptureFixture,
        recorded_spans: InMemorySpanExporter,
    ) -> None:
        secret = "acquisition-of-northwind-traders"
        post = {
            **_CHANNEL_POSTS["value"][0],
            "body": {"contentType": "text", "content": secret},
            "replies": [],
        }
        _ = graph.get(_CHANNEL_MESSAGES_PATH).mock(
            return_value=httpx.Response(200, json={"value": [post]})
        )
        caplog.set_level(logging.DEBUG)

        result = await mcp_client.call_tool(
            "teams_browse_channel", {"team_id": _TEAM_ID, "channel_id": _CHANNEL_ID}
        )

        messages = cast("Sequence[Mapping[str, object]]", _structured(result)["messages"])
        assert messages[0]["body"] == secret, "the post has to have been returned"
        for record in caplog.records:
            assert secret not in _record_text(record), f"logged by {record.name}"
        spans = recorded_spans.get_finished_spans()
        assert spans, "nothing was traced, so the span half of this test asserts over an empty list"
        for span in spans:
            assert secret not in str(span.attributes), f"on span {span.name}"

    @pytest.mark.usefixtures("obo")
    async def test_a_multi_word_query_reaches_graph_as_words_over_the_real_protocol(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        route = graph.post("/search/query").mock(return_value=httpx.Response(200, json=_SEARCH))

        _ = await mcp_client.call_tool("teams_search_messages", {"query": "cut the release"})

        assert _search_query_string(route) == "cut the release"

    @pytest.mark.usefixtures("obo")
    async def test_a_search_with_no_criteria_is_refused_and_says_what_to_add(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        route = graph.post("/search/query").mock(return_value=httpx.Response(200, json=_SEARCH))

        result = await mcp_client.call_tool(
            "teams_search_messages", {"size": 5}, raise_on_error=False
        )

        assert result.is_error
        assert not route.called
        assert "query" in _error_text(result) and "sent_after" in _error_text(result)

    @pytest.mark.usefixtures("obo")
    async def test_the_search_text_reaches_graph_and_nothing_else(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        caplog: pytest.LogCaptureFixture,
        recorded_spans: InMemorySpanExporter,
    ) -> None:
        route = graph.post("/search/query").mock(return_value=httpx.Response(200, json=_SEARCH))
        secret = "acquisition-of-northwind-traders"
        caplog.set_level(logging.DEBUG)

        _ = await mcp_client.call_tool(
            "teams_search_messages", {"query": secret, "sender": "ada@example.invalid"}
        )

        assert secret in route.calls.last.request.content.decode(), (
            "the query has to have reached Graph, or this test proves nothing"
        )
        for record in caplog.records:
            assert secret not in _record_text(record), f"logged by {record.name}"
        spans = recorded_spans.get_finished_spans()
        assert spans, "nothing was traced, so the span half of this test asserts over an empty list"
        for span in spans:
            assert secret not in str(span.attributes), f"on span {span.name}"

    async def test_an_argument_this_tool_does_not_have_is_refused(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        route = graph.get("/me").mock(return_value=httpx.Response(200, json=_ME))

        result = await mcp_client.call_tool(
            "get_me", {"user_id": "00000000-0000-4000-8000-000000000002"}, raise_on_error=False
        )

        assert result.is_error
        assert not route.called
        assert not obo.requested_scopes

    async def test_a_model_walks_from_a_meeting_chat_to_what_was_said_in_the_meeting(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        chats_route = graph.get("/me/chats").mock(
            return_value=httpx.Response(200, json=_MEETING_CHATS)
        )
        meeting = graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=_MEETING))
        listing = graph.get(_TRANSCRIPTS_PATH).mock(
            return_value=httpx.Response(200, json=_TRANSCRIPTS)
        )
        content = graph.get(_CONTENT_PATH).mock(
            return_value=httpx.Response(
                200, content=_TRANSCRIPT_VTT.encode(), headers={"content-type": "text/vtt"}
            )
        )

        listed = _structured(await mcp_client.call_tool("teams_list_chats", {"limit": 5}))
        found = cast("Sequence[Mapping[str, object]]", listed["chats"])
        meeting_uri = found[0]["meeting_uri"]
        available = _structured(
            await mcp_client.call_tool(
                "teams_list_meeting_transcripts", {"meeting_uri": meeting_uri}
            )
        )
        listed_transcripts = cast("Sequence[Mapping[str, object]]", available["transcripts"])
        read = _structured(
            await mcp_client.call_tool(
                "teams_read_transcript", {"uri": listed_transcripts[0]["uri"]}
            )
        )

        assert all(route.called for route in (chats_route, meeting, listing, content))
        assert found[0]["chat_type"] == "meeting"
        assert meeting_uri == _MEETING_URI, "the handle one tool minted is what the other took"
        assert available["status"] == "available"
        assert available["subject"] == "Pricing review"
        assert available["meeting_id"] == _MEETING_ID
        assert available["scan_incomplete"] is None, "nobody asked how far the read got"
        assert [item["transcript_id"] for item in listed_transcripts] == [_TRANSCRIPT_ID]
        assert read["speaker_attribution"] is True
        turns = cast("Sequence[Mapping[str, object]]", read["turns"])
        assert [(turn["speaker"], turn["start_seconds"]) for turn in turns] == [
            ("Grace Hopper", 16.246),
            ("Ada Lovelace", 62.0),
        ]
        assert turns[0]["text"] == "We should raise the floor price by three per cent."
        assert read["next_offset"] is None
        assert content.calls.last.request.headers["authorization"] == f"Bearer {OBO_TOKEN}"
        assert content.calls.last.request.headers["accept"] == "text/vtt"
        assert obo.requested_scopes == [
            ("https://graph.microsoft.com/Chat.Read",),
            (
                "https://graph.microsoft.com/OnlineMeetings.Read",
                "https://graph.microsoft.com/OnlineMeetingTranscript.Read.All",
            ),
            ("https://graph.microsoft.com/OnlineMeetingTranscript.Read.All",),
        ], "the reader needs only transcript access; resolving a join URL is the lister's job"

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize(
        ("tool", "path", "collection", "items", "identifier"),
        [
            (
                "teams_list_meeting_transcripts",
                _TRANSCRIPTS_PATH,
                "transcripts",
                _SERIES_TRANSCRIPTS,
                "transcript_id",
            ),
            (
                "teams_list_meeting_recordings",
                _RECORDINGS_PATH,
                "recordings",
                _SERIES_RECORDINGS,
                "recording_id",
            ),
        ],
        ids=["transcripts", "recordings"],
    )
    async def test_asking_for_the_latest_of_a_series_answers_with_the_latest(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        tool: str,
        path: str,
        collection: str,
        items: dict[str, object],
        identifier: str,
    ) -> None:
        _ = graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=_MEETING))
        _ = graph.get(path).mock(return_value=httpx.Response(200, json=items))
        _ = graph.get("/me").mock(return_value=httpx.Response(200, json=_ME))

        answer = _structured(
            await mcp_client.call_tool(
                tool,
                {"meeting_uri": _MEETING_URI, "limit": 1, "include_scan_completeness": True},
            )
        )

        listed = cast("Sequence[Mapping[str, object]]", answer[collection])
        assert [item[identifier] for item in listed] == ["week-3"], "the newest, not the first"
        assert answer["status"] == "available"
        assert len(listed) == 1, "a full window: the two older occurrences are behind it"
        assert answer["scan_incomplete"] is False, (
            "and the collection was read to the end, so this IS the meeting's latest — the two "
            "facts one flag could not tell apart"
        )

    @pytest.mark.parametrize(
        ("tool", "path", "collection", "identifier"),
        [
            ("teams_list_meeting_transcripts", _TRANSCRIPTS_PATH, "transcripts", "transcript_id"),
            ("teams_list_meeting_recordings", _RECORDINGS_PATH, "recordings", "recording_id"),
        ],
        ids=["transcripts", "recordings"],
    )
    async def test_a_meeting_larger_than_one_call_reads_answers_within_what_it_read(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
        tool: str,
        path: str,
        collection: str,
        identifier: str,
    ) -> None:
        _ = graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=_MEETING))
        _ = graph.get(path).mock(return_value=httpx.Response(200, json=_daily_series()))
        _ = graph.get("/me").mock(return_value=httpx.Response(200, json=_ME))

        newest = _structured(
            await mcp_client.call_tool(
                tool,
                {"meeting_uri": _MEETING_URI, "limit": 1, "include_scan_completeness": True},
            )
        )
        again = _structured(await mcp_client.call_tool(tool, {"meeting_uri": _MEETING_URI}))

        listed = cast("Sequence[Mapping[str, object]]", newest[collection])
        repeated = cast("Sequence[Mapping[str, object]]", again[collection])
        assert len(obo.requested_scopes) == 2, "one delegated exchange per call, both made"
        assert [item[identifier] for item in listed] == ["day-199"], "the newest of what was read"
        assert newest["scan_incomplete"] is True, (
            "the read stopped at the cap, and a caller that asked has to be told"
        )
        assert again["status"] == "available", (
            "a scan that stops at the cap still answers with rows; only an empty listing is a "
            "different status"
        )
        assert again["scan_incomplete"] is None, "nothing asked about the scan on this call"
        assert [item[identifier] for item in repeated][:1] == ["day-199"], (
            "no argument reaches past the cap, so a second call reads the same rows"
        )
        assert len(repeated) == 20, "and cuts a full default limit out of them"

    async def test_a_model_walks_from_a_meeting_chat_to_whether_the_call_was_recorded(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        chats_route = graph.get("/me/chats").mock(
            return_value=httpx.Response(200, json=_MEETING_CHATS)
        )
        meeting = graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=_MEETING))
        listing = graph.get(_RECORDINGS_PATH).mock(
            return_value=httpx.Response(200, json=_RECORDINGS)
        )
        me = graph.get("/me").mock(return_value=httpx.Response(200, json=_ME))
        video = graph.get(_RECORDING_CONTENT_PATH).mock(
            return_value=httpx.Response(200, content=b"synthetic mp4 bytes")
        )

        listed = _structured(await mcp_client.call_tool("teams_list_chats", {"limit": 5}))
        found = cast("Sequence[Mapping[str, object]]", listed["chats"])
        meeting_uri = found[0]["meeting_uri"]
        available = _structured(
            await mcp_client.call_tool(
                "teams_list_meeting_recordings", {"meeting_uri": meeting_uri}
            )
        )

        assert all(route.called for route in (chats_route, meeting, listing, me))
        assert not video.called, "listing a recording must never fetch it"
        assert available["status"] == "available"
        assert available["subject"] == "Pricing review"
        assert available["scan_incomplete"] is None, "nobody asked how far the read got"
        recorded = cast("Sequence[Mapping[str, object]]", available["recordings"])
        assert len(recorded) == 1
        assert recorded[0]["duration_seconds"] == pytest.approx(2831.913)
        assert recorded[0]["content_access"] == "organizer_only"
        assert recorded[0]["organizer_user_id"] == "00000000-0000-4000-8000-000000000002"
        assert (
            recorded[0]["content_correlation_id"]
            == _TRANSCRIPTS["value"][0]["contentCorrelationId"]
        ), "the bridge to the readable artifact is Microsoft's own, and both tools report it"
        assert listing.calls.last.request.headers["authorization"] == f"Bearer {OBO_TOKEN}"
        assert obo.requested_scopes == [
            ("https://graph.microsoft.com/Chat.Read",),
            (
                "https://graph.microsoft.com/OnlineMeetings.Read",
                "https://graph.microsoft.com/OnlineMeetingRecording.Read.All",
                "https://graph.microsoft.com/User.Read",
            ),
        ], "resolving the meeting, listing recordings, and finding out who is asking"

    @pytest.mark.usefixtures("obo")
    async def test_the_tenant_transcript_switch_does_not_take_the_recording_answer_with_it(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=_MEETING))
        graph.get(_TRANSCRIPTS_PATH).mock(return_value=httpx.Response(403, json=_TENANT_SWITCH_OFF))
        graph.get(_RECORDINGS_PATH).mock(return_value=httpx.Response(200, json=_RECORDINGS))
        graph.get("/me").mock(return_value=httpx.Response(200, json=_ME))

        refused = await mcp_client.call_tool(
            "teams_list_meeting_transcripts", {"meeting_uri": _MEETING_URI}, raise_on_error=False
        )
        answered = await mcp_client.call_tool(
            "teams_list_meeting_recordings", {"meeting_uri": _MEETING_URI}, raise_on_error=False
        )

        assert refused.is_error
        assert "EnableGraphTranscriptAccess" in _error_text(refused)
        assert not answered.is_error, "the switch Microsoft scopes to transcripts must stop there"
        body = _structured(answered)
        assert body["status"] == "available"
        assert len(cast("Sequence[object]", body["recordings"])) == 1

    @pytest.mark.usefixtures("obo")
    async def test_nothing_about_a_recording_reaches_a_log_or_a_span(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        caplog: pytest.LogCaptureFixture,
        recorded_spans: InMemorySpanExporter,
    ) -> None:
        secret = "acquisition-of-northwind-traders"
        meeting = {"value": [{**_MEETING["value"][0], "subject": secret}]}
        graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=meeting))
        graph.get(_RECORDINGS_PATH).mock(return_value=httpx.Response(200, json=_RECORDINGS))
        graph.get("/me").mock(return_value=httpx.Response(200, json=_ME))
        caplog.set_level(logging.DEBUG)

        result = await mcp_client.call_tool(
            "teams_list_meeting_recordings", {"meeting_uri": _MEETING_URI}
        )

        assert _structured(result)["subject"] == secret, "the subject has to have been returned"
        for record in caplog.records:
            assert secret not in _record_text(record), f"logged by {record.name}"
        spans = recorded_spans.get_finished_spans()
        assert spans, "nothing was traced, so the span half of this test asserts over an empty list"
        for span in spans:
            assert secret not in str(span.attributes), f"on span {span.name}"

    @pytest.mark.usefixtures("obo")
    async def test_the_transcript_text_reaches_the_caller_and_no_log_or_span(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        caplog: pytest.LogCaptureFixture,
        recorded_spans: InMemorySpanExporter,
    ) -> None:
        secret = "acquisition-of-northwind-traders"
        vtt = f"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n<v Ada Lovelace>{secret}</v>\n"
        graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=_MEETING))
        graph.get(_TRANSCRIPTS_PATH).mock(return_value=httpx.Response(200, json=_TRANSCRIPTS))
        _ = graph.get(_CONTENT_PATH).mock(return_value=httpx.Response(200, content=vtt.encode()))
        caplog.set_level(logging.DEBUG)

        result = await mcp_client.call_tool(
            "teams_read_transcript",
            {"uri": f"teams:///transcripts/{_MEETING_ID}/{_TRANSCRIPT_ID}"},
        )

        turns = cast("Sequence[Mapping[str, object]]", _structured(result)["turns"])
        assert turns[0]["text"] == secret, "the transcript has to have been returned"
        for record in caplog.records:
            assert secret not in _record_text(record), f"logged by {record.name}"
        spans = recorded_spans.get_finished_spans()
        assert spans, "nothing was traced, so the span half of this test asserts over an empty list"
        for span in spans:
            assert secret not in str(span.attributes), f"on span {span.name}"

    @pytest.mark.usefixtures("obo")
    async def test_a_transcript_is_read_narrowed_to_a_speaker_and_to_a_stretch_of_the_meeting(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        content = graph.get(_CONTENT_PATH).mock(
            return_value=httpx.Response(200, content=_TRANSCRIPT_VTT.encode())
        )
        uri = f"teams:///transcripts/{_MEETING_ID}/{_TRANSCRIPT_ID}"

        by_speaker = _structured(
            await mcp_client.call_tool("teams_read_transcript", {"uri": uri, "speaker": "grace"})
        )
        by_time = _structured(
            await mcp_client.call_tool("teams_read_transcript", {"uri": uri, "from_seconds": 20})
        )

        assert [
            turn["speaker"] for turn in cast("Sequence[Mapping[str, object]]", by_speaker["turns"])
        ] == ["Grace Hopper"]
        assert by_speaker["speaker_attribution"] is True
        assert by_speaker["next_offset"] is None, "one turn matched and one turn came back"
        turns = cast("Sequence[Mapping[str, object]]", by_time["turns"])
        assert [turn["start_seconds"] for turn in turns] == [62.0]
        assert content.call_count == 2, "paging and filtering are over the parsed turns, not Graph"

    @pytest.mark.usefixtures("obo")
    async def test_a_padded_speaker_filter_still_names_the_speaker_over_the_protocol(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        _ = graph.get(_CONTENT_PATH).mock(
            return_value=httpx.Response(200, content=_TRANSCRIPT_VTT.encode())
        )

        read = _structured(
            await mcp_client.call_tool(
                "teams_read_transcript",
                {
                    "uri": f"teams:///transcripts/{_MEETING_ID}/{_TRANSCRIPT_ID}",
                    "speaker": " grace ",
                },
            )
        )

        assert [
            turn["speaker"] for turn in cast("Sequence[Mapping[str, object]]", read["turns"])
        ] == ["Grace Hopper"]

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize(
        ("filters", "named"),
        [
            ({"from_seconds": 60, "to_seconds": 30}, "from_seconds"),
            ({"speaker": ""}, "speaker"),
            ({"speaker": "   "}, "speaker"),
            ({"speaker": "\t\n"}, "speaker"),
        ],
        ids=["inverted-window", "empty-speaker", "blank-speaker", "tabbed-speaker"],
    )
    async def test_a_filter_no_transcript_could_satisfy_is_refused_before_any_graph_request(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        filters: Mapping[str, object],
        named: str,
    ) -> None:
        content = graph.get(_CONTENT_PATH).mock(
            return_value=httpx.Response(200, content=_TRANSCRIPT_VTT.encode())
        )

        result = await mcp_client.call_tool(
            "teams_read_transcript",
            {"uri": f"teams:///transcripts/{_MEETING_ID}/{_TRANSCRIPT_ID}", **filters},
            raise_on_error=False,
        )

        assert result.is_error
        assert named in _error_text(result), _error_text(result)
        assert not content.called


class TestTheTransportTheToolsShare:
    async def test_every_tool_is_handed_the_same_transport(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        built: list[httpx.AsyncClient] = []

        def record(settings: GraphSettings) -> httpx.AsyncClient:
            transport = create_graph_transport(settings)
            built.append(transport)
            return transport

        monkeypatch.setattr("office_365_mcp.app.create_graph_transport", record)

        async with Client(FastMCPTransport(_server_of(_build_app()))) as client:
            tools = await client.list_tools()

        assert tools, "no tools registered, so sharing one transport asserts nothing"
        assert len(built) == 1, f"{len(built)} transports built for one app"


class TestWhatAModelIsToldWhenGraphRefuses:
    async def test_a_missing_permission_names_the_permission(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        graph.get("/me").mock(
            return_value=httpx.Response(
                403,
                headers={"request-id": "synthetic-request-id"},
                json={"error": {"code": "Authorization_RequestDenied", "message": "denied"}},
            )
        )

        result = await mcp_client.call_tool("get_me", {}, raise_on_error=False)

        assert result.is_error
        message = _error_text(result)
        assert "User.Read" in message
        assert "administrator" in message
        assert "synthetic-request-id" in message
        assert obo.requested_scopes

    @pytest.mark.parametrize(
        ("tool", "arguments", "path", "permission", "not_named"),
        [
            (
                "teams_list_my_teams",
                {},
                "/me/joinedTeams",
                "Team.ReadBasic.All",
                "Channel.ReadBasic.All",
            ),
            (
                "teams_list_channels",
                {"team_id": _TEAM_ID},
                _CHANNELS_PATH,
                "Channel.ReadBasic.All",
                "Team.ReadBasic.All",
            ),
            (
                "teams_browse_channel",
                {"team_id": _TEAM_ID, "channel_id": _CHANNEL_ID},
                _CHANNEL_MESSAGES_PATH,
                "ChannelMessage.Read.All",
                "Channel.ReadBasic.All",
            ),
        ],
    )
    @pytest.mark.usefixtures("obo")
    async def test_each_channel_tool_names_only_the_permission_its_own_request_needs(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        tool: str,
        arguments: dict[str, str],
        path: str,
        permission: str,
        not_named: str,
    ) -> None:
        _ = graph.get(path).mock(
            return_value=httpx.Response(
                403,
                headers={"request-id": "synthetic-request-id"},
                json={"error": {"code": "Authorization_RequestDenied", "message": "denied"}},
            )
        )

        result = await mcp_client.call_tool(tool, arguments, raise_on_error=False)

        assert result.is_error
        message = _error_text(result)
        assert permission in message
        assert not_named not in message
        assert "administrator" in message
        assert "synthetic-request-id" in message

    async def test_an_unconsented_channel_browse_names_the_message_permission(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        route = graph.get(_CHANNEL_MESSAGES_PATH).mock(
            return_value=httpx.Response(200, json=_CHANNEL_POSTS)
        )
        obo.refusal = ClientAuthenticationError(
            message=(
                "AADSTS65001: The user or administrator has not consented to use the application "
                + "with ID '1f2e3d4c-5b6a-7988-9a0b-1c2d3e4f5061'."
            )
        )

        result = await mcp_client.call_tool(
            "teams_browse_channel",
            {"team_id": _TEAM_ID, "channel_id": _CHANNEL_ID},
            raise_on_error=False,
        )

        assert result.is_error
        message = _error_text(result)
        assert "ChannelMessage.Read.All" in message, message
        assert "administrator" in message
        assert "AADSTS65001" in message
        assert "resolve dependency" not in message
        assert not route.called, "no token means no Graph request was ever made"

    @pytest.mark.usefixtures("obo")
    async def test_a_refused_search_names_both_permissions_it_was_made_under(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        graph.post("/search/query").mock(
            return_value=httpx.Response(
                403,
                headers={"request-id": "synthetic-request-id"},
                json={"error": {"code": "Authorization_RequestDenied", "message": "denied"}},
            )
        )

        result = await mcp_client.call_tool(
            "teams_search_messages", {"query": "release"}, raise_on_error=False
        )

        assert result.is_error
        message = _error_text(result)
        assert "Chat.Read" in message, message
        assert "ChannelMessage.Read.All" in message, message
        assert "delegated permissions" in message, "plural, or it reads as one of them"
        assert "administrator" in message
        assert "synthetic-request-id" in message

    async def test_an_unconsented_search_names_both_permissions_it_asked_for(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        route = graph.post("/search/query").mock(return_value=httpx.Response(200, json=_SEARCH))
        obo.refusal = ClientAuthenticationError(
            message=(
                "AADSTS65001: The user or administrator has not consented to use the application "
                + "with ID '1f2e3d4c-5b6a-7988-9a0b-1c2d3e4f5061'."
            )
        )

        result = await mcp_client.call_tool(
            "teams_search_messages", {"query": "release"}, raise_on_error=False
        )

        assert result.is_error
        message = _error_text(result)
        assert "Chat.Read" in message, message
        assert "ChannelMessage.Read.All" in message, message
        assert "administrator" in message
        assert "AADSTS65001" in message
        assert "resolve dependency" not in message
        assert not route.called, "no token means no search was ever made"

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize(
        "tool",
        ["teams_list_meeting_transcripts", "teams_read_transcript"],
        ids=["listing", "reading"],
    )
    async def test_the_tenant_transcript_switch_sends_the_caller_to_a_teams_administrator(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        tool: str,
    ) -> None:
        graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=_MEETING))
        graph.get(_TRANSCRIPTS_PATH).mock(
            return_value=httpx.Response(
                403, headers={"request-id": "synthetic-request-id"}, json=_TENANT_SWITCH_OFF
            )
        )
        graph.get(_CONTENT_PATH).mock(
            return_value=httpx.Response(
                403, headers={"request-id": "synthetic-request-id"}, json=_TENANT_SWITCH_OFF
            )
        )
        arguments = {
            "teams_list_meeting_transcripts": {"meeting_uri": _MEETING_URI},
            "teams_read_transcript": {
                "uri": f"teams:///transcripts/{_MEETING_ID}/{_TRANSCRIPT_ID}"
            },
        }[tool]

        refused = await mcp_client.call_tool(tool, arguments, raise_on_error=False)

        assert refused.is_error
        message = _error_text(refused)
        assert "EnableGraphTranscriptAccess" in message
        assert "Teams administrator" in message
        assert "sign in again will not change it" in message
        assert "OnlineMeetingTranscript.Read.All" not in message, (
            "no permission is missing; naming one sends an administrator after nothing"
        )
        assert "synthetic-request-id" in message, "an operator still needs the evidence"

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize(
        ("tool", "argument", "uri"),
        [
            ("teams_list_meeting_transcripts", "meeting_uri", "teams:///transcripts/a/b"),
            ("teams_list_meeting_transcripts", "meeting_uri", "19:meeting_x@thread.v2"),
            ("teams_read_transcript", "uri", "teams:///meetings/https%3A%2F%2Fx.invalid%2Fa"),
            ("teams_read_transcript", "uri", "teams:///chats/19%3Ax%40thread.v2/messages/1"),
            ("teams_list_meeting_recordings", "meeting_uri", "teams:///transcripts/a/b"),
            ("teams_list_meeting_recordings", "meeting_uri", "19:meeting_x@thread.v2"),
        ],
    )
    async def test_each_meeting_tool_refuses_the_other_ones_handle_and_says_where_to_get_its_own(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        tool: str,
        argument: str,
        uri: str,
    ) -> None:
        meetings = graph.get(_MEETINGS_PATH).mock(return_value=httpx.Response(200, json=_MEETING))
        content = graph.get(_CONTENT_PATH).mock(
            return_value=httpx.Response(200, content=_TRANSCRIPT_VTT.encode())
        )

        result = await mcp_client.call_tool(tool, {argument: uri}, raise_on_error=False)

        assert result.is_error
        assert not meetings.called and not content.called, "a bad handle costs no Graph request"
        message = _error_text(result)
        expected = {
            "teams_list_meeting_transcripts": (
                "teams:///meetings/{join_web_url}",
                "teams_list_chats",
            ),
            "teams_read_transcript": (
                "teams:///transcripts/{meeting_id}/{transcript_id}",
                "teams_list_meeting_transcripts",
            ),
            "teams_list_meeting_recordings": (
                "teams:///meetings/{join_web_url}",
                "teams_list_chats",
            ),
        }[tool]
        for fragment in expected:
            assert fragment in message, message
        assert "fail identically" in message, "and it is not worth retrying"

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize(
        ("tool", "clause"),
        [
            (
                "teams_list_meeting_transcripts",
                "handle is teams_read_transcript's. This tool is what produces it",
            ),
            (
                "teams_list_meeting_recordings",
                "No recording is addressable here",
            ),
        ],
        ids=["transcripts", "recordings"],
    )
    async def test_each_meeting_listers_refusal_keeps_the_sentence_only_it_can_say(
        self, mcp_client: Client[FastMCPTransport], tool: str, clause: str
    ) -> None:
        result = await mcp_client.call_tool(
            tool, {"meeting_uri": "teams:///transcripts/a/b"}, raise_on_error=False
        )

        assert result.is_error
        assert clause in _error_text(result), _error_text(result)

    @pytest.mark.usefixtures("obo")
    async def test_a_transcript_graph_will_not_return_blames_the_meeting_window_not_the_handle(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        graph.get(_CONTENT_PATH).mock(
            return_value=httpx.Response(
                404,
                headers={"request-id": "synthetic-request-id"},
                json={"error": {"code": "NotFound", "message": "Not Found"}},
            )
        )

        result = await mcp_client.call_tool(
            "teams_read_transcript",
            {"uri": f"teams:///transcripts/{_MEETING_ID}/{_TRANSCRIPT_ID}"},
            raise_on_error=False,
        )

        assert result.is_error
        message = _error_text(result)
        assert "expires" in message
        assert "teams_list_meeting_transcripts" in message
        assert "teams_browse_channel" not in message
        assert "synthetic-request-id" in message

    @pytest.mark.parametrize(
        "uri",
        [
            "mail:///messages/AAMkAGI2",
            "teams:///chats/19%3Arelease%40thread.v2",
            "https://teams.microsoft.com/l/message/19%3Ageneral/1770000000000",
        ],
    )
    async def test_a_handle_this_connector_cannot_read_shows_the_shapes_it_can(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        uri: str,
        obo: _StubOboCredential,
    ) -> None:
        route = graph.get(_MESSAGE_PATH).mock(return_value=httpx.Response(200, json=_MESSAGE))

        result = await mcp_client.call_tool(
            "teams_read_message", {"uri": uri}, raise_on_error=False
        )

        assert result.is_error
        assert not route.called
        message = _error_text(result)
        assert "teams:///chats/{chat_id}/messages/{message_id}" in message
        assert "teams:///teams/{team_id}/channels/{channel_id}/messages/{message_id}" in message
        assert "teams_search_messages" in message
        assert obo.requested_scopes, "the handle is parsed inside the tool, after the exchange"

    @pytest.mark.usefixtures("obo")
    async def test_a_message_graph_will_not_return_is_not_reported_as_never_existing(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        _ = graph.get(_MESSAGE_PATH).mock(
            return_value=httpx.Response(
                404,
                headers={"request-id": "synthetic-request-id"},
                json={"error": {"code": "NotFound", "message": "Not Found"}},
            )
        )

        result = await mcp_client.call_tool(
            "teams_read_message", {"uri": _MESSAGE_URI}, raise_on_error=False
        )

        assert result.is_error
        message = _error_text(result)
        assert "did not read the message" in message
        assert "not evidence that the message does not exist" in message
        assert "synthetic-request-id" in message, "the id Microsoft support asks for first"
        assert "verbatim" not in message, "the handle did come from a tool response"

    @pytest.mark.usefixtures("obo")
    async def test_the_advice_for_an_unreadable_reply_terminates_instead_of_looping(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        _ = graph.get(_MESSAGE_PATH).mock(
            return_value=httpx.Response(
                404,
                headers={"request-id": "synthetic-request-id"},
                json={"error": {"code": "NotFound", "message": "Not Found"}},
            )
        )

        result = await mcp_client.call_tool(
            "teams_read_message", {"uri": _MESSAGE_URI}, raise_on_error=False
        )

        message = _error_text(result)
        assert "replies of the posts on the page it returns" in message, message
        assert "no route to its full text" in message
        assert "a page read again returns the same window" in message
        assert "stop looking" in message

    @pytest.mark.usefixtures("obo")
    async def test_a_refused_read_names_only_the_permission_that_surface_needs(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        _ = graph.get(_MESSAGE_PATH).mock(
            return_value=httpx.Response(
                403, json={"error": {"code": "Authorization_RequestDenied", "message": "denied"}}
            )
        )

        result = await mcp_client.call_tool(
            "teams_read_message", {"uri": _MESSAGE_URI}, raise_on_error=False
        )

        assert result.is_error
        message = _error_text(result)
        assert "Chat.Read" in message
        assert "administrator" in message
        assert "ChannelMessage.Read.All" not in message, "this read was in a chat"

    @pytest.mark.usefixtures("obo")
    async def test_a_refused_channel_read_names_the_channel_permission_instead(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
    ) -> None:
        team = "8a9c3c47-0f9e-4a24-9b1e-2f0d5c6b7a81"
        _ = graph.get(
            f"/teams/{team}/channels/19%3Ageneral%40thread.tacv2/messages/1770000000000"
        ).mock(
            return_value=httpx.Response(
                403, json={"error": {"code": "Authorization_RequestDenied", "message": "denied"}}
            )
        )

        result = await mcp_client.call_tool(
            "teams_read_message",
            {
                "uri": (
                    f"teams:///teams/{team}/channels/19%3Ageneral%40thread.tacv2"
                    + "/messages/1770000000000"
                )
            },
            raise_on_error=False,
        )

        assert result.is_error
        message = _error_text(result)
        assert "ChannelMessage.Read.All" in message
        assert "Chat.Read" not in message, "this read was in a channel"

    async def test_a_permission_nobody_consented_to_names_it_too(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        obo: _StubOboCredential,
    ) -> None:
        route = graph.get("/me").mock(return_value=httpx.Response(200, json=_ME))
        obo.refusal = ClientAuthenticationError(
            message=(
                "AADSTS65001: The user or administrator has not consented to use the application "
                + "with ID '1f2e3d4c-5b6a-7988-9a0b-1c2d3e4f5061'."
            )
        )

        result = await mcp_client.call_tool("get_me", {}, raise_on_error=False)

        assert result.is_error
        message = _error_text(result)
        assert "User.Read" in message, message
        assert "administrator" in message
        assert "AADSTS65001" in message
        assert "resolve dependency" not in message
        assert not route.called

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize("status", [400, 409])
    async def test_a_rejected_request_tells_the_model_graphs_own_reason(
        self, mcp_client: Client[FastMCPTransport], graph: respx.MockRouter, status: int
    ) -> None:
        _ = graph.get("/me").mock(
            return_value=httpx.Response(
                status,
                headers={"request-id": "synthetic-request-id"},
                json={
                    "error": {
                        "code": "ErrorInvalidRequest",
                        "message": "The 'start' value must be earlier than 'end'.",
                    }
                },
            )
        )

        result = await mcp_client.call_tool("get_me", {}, raise_on_error=False)

        assert result.is_error
        message = _error_text(result)
        assert "\"The 'start' value must be earlier than 'end'.\"" in message, message
        assert "fail the same way" in message
        assert "synthetic-request-id" in message

    @pytest.mark.usefixtures("obo")
    async def test_graphs_reason_arrives_as_one_line_of_at_most_300_characters(
        self, mcp_client: Client[FastMCPTransport], graph: respx.MockRouter
    ) -> None:
        _ = graph.get("/me").mock(
            return_value=httpx.Response(
                400,
                json={
                    "error": {
                        "code": "BadRequest",
                        "message": "Invalid filter clause:\r\n\tsubject eq\x00 \u202e'"
                        + "x" * 1000,
                    }
                },
            )
        )

        result = await mcp_client.call_tool("get_me", {}, raise_on_error=False)

        message = _error_text(result)
        opening = "Invalid filter clause: subject eq '"
        reason = opening + "x" * (299 - len(opening)) + "\u2026"
        assert len(reason) == 300
        assert f'"{reason}"' in message, message
        assert not any(character in message for character in "\r\n\t\x00\u202e")

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize(
        "error",
        [
            {"code": "ErrorInvalidRequest"},
            {"code": "ErrorInvalidRequest", "message": ""},
            {"code": "ErrorInvalidRequest", "message": " \r\n\x00 "},
        ],
        ids=["absent", "empty", "blank"],
    )
    async def test_a_rejection_without_a_reason_gets_only_the_fixed_advice(
        self,
        mcp_client: Client[FastMCPTransport],
        graph: respx.MockRouter,
        error: dict[str, str],
    ) -> None:
        _ = graph.get("/me").mock(
            return_value=httpx.Response(
                400, headers={"request-id": "synthetic-request-id"}, json={"error": error}
            )
        )

        result = await mcp_client.call_tool("get_me", {}, raise_on_error=False)

        assert _error_text(result) == (
            "Microsoft 365 rejected this request because it is a bad request, not an outage or a "
            + "permission problem. If you call this tool again with the same arguments, the call "
            + "will fail the same way. "
            + "(HTTP 400, Graph error code ErrorInvalidRequest, Graph request id "
            + "synthetic-request-id)"
        )

    @pytest.mark.usefixtures("obo")
    @pytest.mark.parametrize("status", [401, 403, 404, 500])
    async def test_a_refusal_whose_advice_is_complete_leaves_graphs_reason_out(
        self, mcp_client: Client[FastMCPTransport], graph: respx.MockRouter, status: int
    ) -> None:
        _ = graph.get("/me").mock(
            return_value=httpx.Response(
                status,
                json={"error": {"code": "Denied", "message": "Item 'Board minutes' is private."}},
            )
        )

        result = await mcp_client.call_tool("get_me", {}, raise_on_error=False)

        assert result.is_error
        message = _error_text(result)
        assert "Board minutes" not in message, "the advice must not repeat the message of Graph"
        assert "gave this reason" not in message, message
