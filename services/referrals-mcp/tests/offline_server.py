# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

"""The server with fakes in place of the upstream and the stores. The tests build it, and so
does `uv run poe architecture`, which lists its tools.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import re

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.transports import FastMCPTransport
from fastmcp.server.auth import AuthProvider
import httpx2
from mcp_configs import RetrySettings
from pydantic import AnyHttpUrl
from pydantic import TypeAdapter

from referrals_mcp.contexts import handle_key
from referrals_mcp.contexts import JobSettings
from referrals_mcp.contexts import NetworkSettings
from referrals_mcp.contexts import ReportSettings
from referrals_mcp.mcp import create_server
from referrals_mcp.upstream import UpstreamSettings

SPACE_ID = "assistant_fake_space"
NETWORK_SPACE_ID = "assistant_fake_network_space"
# Fixed, so a test can seal a job id of its own.
HANDLE_KEY = handle_key("a-fake-signing-key-of-32-characters")

type McpClient = Client[FastMCPTransport]


class PollingClient(Client[FastMCPTransport]):
    """A client that does not advertise the tasks extension, as one that predates it."""

    _auto_internal_extensions: bool = False


_MESSAGES = re.compile(r"^/space/chat/(?P<chat_id>[^/]+)/messages$")
_CHAT = re.compile(r"^/space/chat/(?P<chat_id>[^/]+)$")
_FILE = re.compile(r"^/content/(?P<content_id>[^/]+)/file$")
_BODY = TypeAdapter(dict[str, object])
# unique-api sends every field of a message, null when it has no value.
_UNSET_MESSAGE: dict[str, object] = {
    "object": "message",
    "text": None,
    "createdAt": None,
    "completedAt": None,
    "stoppedStreamingAt": None,
    "userAbortedAt": None,
    "turnInterruptionReason": None,
    "previousMessageId": None,
    "responseTurnId": None,
    "segmentIndex": None,
    "segmentKind": None,
    "references": [],
}


def _message(**fields: object) -> dict[str, object]:
    return {**_UNSET_MESSAGE, **fields}


def fake_upstream_settings() -> UpstreamSettings:
    """Every field given and no `.env` read, so a developer's own (an API key, say) never
    reaches the tests. Retries never wait.
    """
    return UpstreamSettings(
        api_url=AnyHttpUrl("http://unique-api.test"),
        company_id="company_fake",
        user_id="user_fake",
        app_id=None,
        api_key=None,
        timeout_seconds=30,
        retry=RetrySettings(max_attempts=3, max_wait_seconds=0, statuses=frozenset({429, 503})),
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )


def fake_report_settings() -> ReportSettings:
    return ReportSettings(
        space_id=SPACE_ID,
        max_run_seconds=5,
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )


def fake_network_settings() -> NetworkSettings:
    return NetworkSettings(
        space_id=NETWORK_SPACE_ID,
        max_run_seconds=5,
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )


def fake_job_settings() -> JobSettings:
    """Polls without waiting, and gives up waiting on a tool call quickly."""
    return JobSettings(
        wait_seconds=0.2,
        poll_interval_seconds=0.001,
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )


class FakeSpace:
    """Unique's space API: each question in a chat has been answered by the first poll, unless
    `hold` keeps the answer to the latest one running.

    `question` adds fields to the question messages, `answer` replaces the fields of the
    assistant's message. A question takes the next of `answers` when there is one, and `answer`
    otherwise. `segments`, when set, answers the latest question with these messages instead, as
    a turn split into segments, numbered from 0 unless a segment gives its own `segmentIndex`.
    The next polls answer with the statuses in `poll_errors`, in order, with `error_body`, and
    the next deletes with the statuses in `delete_errors`, the next questions with those in
    `message_errors`, and the next `garbled_polls` polls with a body of another shape. A deleted
    chat's messages are not found, as unique-api answers. `files` holds the knowledge base's
    files by content id. Every request is kept in `requests`.
    """

    def __init__(self) -> None:
        self.hold: bool = False
        self.poll_errors: list[int] = []
        self.answer: dict[str, object] = {
            "text": "## Executive summary\nNo verifiable information identified.",
            "completedAt": "2026-12-11T10:00:00.000Z",
            "references": [
                {
                    "name": "Commercial register",
                    "url": "https://registry.example/1",
                    "sequenceNumber": 2,
                },
                {"name": "Local news", "url": "https://news.example/a", "sequenceNumber": 1},
                {"name": "Uploaded file", "sequenceNumber": 3},
            ],
        }
        self.answers: list[dict[str, object]] = []
        self.segments: list[dict[str, object]] | None = None
        self.question: dict[str, object] = {}
        self.requests: list[httpx2.Request] = []
        self.deleted: list[str] = []
        self.delete_errors: list[int] = []
        self.message_errors: list[int] = []
        self.garbled_polls: int = 0
        self.files: dict[str, str] = {}
        # Each chat's questions in order, with the answer each took from `answers`, if any.
        self._questions: dict[str, list[tuple[str, dict[str, object] | None]]] = {}
        self.error_body: dict[str, object] = {}

    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self._handle)

    def bodies(self, path: str) -> list[dict[str, object]]:
        """The JSON bodies sent to `path`, in order."""
        return [
            _BODY.validate_json(request.content)
            for request in self.requests
            if request.url.path == path
        ]

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "POST" and path == "/space/chat":
            chat_id = f"chat_{len(self._questions) + 1}"
            self._questions[chat_id] = []
            return httpx2.Response(201, json={"id": chat_id, "object": "chat"})
        if request.method == "POST" and path == "/space/message":
            if self.message_errors:
                return httpx2.Response(self.message_errors.pop(0), json=self.error_body)
            chat_id = str(_BODY.validate_json(request.content)["chatId"])
            asked = self._questions[chat_id]
            question_id = f"{chat_id}_question" + (f"_{len(asked) + 1}" if asked else "")
            asked.append((question_id, self.answers.pop(0) if self.answers else None))
            question = _message(id=question_id, chatId=chat_id, role="USER", text="The prompt")
            return httpx2.Response(201, json=question)
        if request.method == "GET" and (listed := _MESSAGES.match(path)):
            if self.poll_errors:
                return httpx2.Response(self.poll_errors.pop(0), json=self.error_body)
            if self.garbled_polls:
                self.garbled_polls -= 1
                return httpx2.Response(200, json={"unexpected": True})
            if listed["chat_id"] in self.deleted:
                return httpx2.Response(404, json={"message": "Chat not found"})
            messages = self._messages(listed["chat_id"])
            return httpx2.Response(200, json={"messages": messages, "totalCount": len(messages)})
        if request.method == "DELETE" and (chat := _CHAT.match(path)):
            if self.delete_errors:
                return httpx2.Response(self.delete_errors.pop(0), json=self.error_body)
            self.deleted.append(chat["chat_id"])
            return httpx2.Response(200, json={"id": chat["chat_id"], "object": "deleted-chat"})
        if request.method == "GET" and (file := _FILE.match(path)):
            content = self.files.get(file["content_id"])
            if content is None:
                return httpx2.Response(404, json={"message": "Not found"})
            return httpx2.Response(200, text=content)
        return httpx2.Response(404)

    def _messages(self, chat_id: str) -> list[dict[str, object]]:
        asked = self._questions[chat_id]
        messages: list[dict[str, object]] = []
        for position, (question_id, answer) in enumerate(asked):
            latest = position == len(asked) - 1
            messages.append(
                _message(id=question_id, role="USER", text="The prompt", **self.question)
            )
            messages.extend(self._answer(question_id, answer, latest=latest))
        return messages

    def _answer(
        self, question_id: str, answer: dict[str, object] | None, *, latest: bool
    ) -> list[dict[str, object]]:
        running = _message(
            id=f"{question_id}_answer",
            role="ASSISTANT",
            previousMessageId=question_id,
            text="Searching",
        )
        if latest and self.hold:
            return [running]
        if not latest or self.segments is None:
            return [{**running, **(self.answer if answer is None else answer)}]
        return [
            _message(
                **{
                    "id": f"{question_id}_segment_{position}",
                    "role": "ASSISTANT",
                    "previousMessageId": question_id,
                    "responseTurnId": question_id,
                    "segmentIndex": position,
                    **segment,
                }
            )
            for position, segment in enumerate(self.segments)
        ]


def unanswered_upstream() -> httpx2.MockTransport:
    return httpx2.MockTransport(lambda _request: httpx2.Response(404))


def build_server(
    upstream_settings: UpstreamSettings,
    report_settings: ReportSettings,
    upstream_transport: httpx2.MockTransport,
    *,
    auth: AuthProvider | None = None,
) -> FastMCP:
    return create_server(
        upstream_settings,
        jobs=fake_job_settings(),
        reports=report_settings,
        network=fake_network_settings(),
        auth=auth,
        handle_key=HANDLE_KEY,
        transport=upstream_transport,
    )


@asynccontextmanager
async def offline_server() -> AsyncGenerator[FastMCP]:
    yield build_server(fake_upstream_settings(), fake_report_settings(), unanswered_upstream())
