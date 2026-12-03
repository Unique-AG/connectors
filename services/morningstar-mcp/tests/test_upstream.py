import asyncio
import base64
from collections.abc import AsyncIterator
import json
import logging
from typing import cast

import httpx2
from mcp_configs import RetrySettings
from pydantic import SecretStr
import pytest

from morningstar_mcp.shared import UpstreamCredentials
from morningstar_mcp.shared import UpstreamToken
from morningstar_mcp.upstream import open_upstream
from morningstar_mcp.upstream import TOKEN_SECONDS
from morningstar_mcp.upstream import UpstreamError
from morningstar_mcp.upstream import UpstreamSettings
from morningstar_mcp.upstream import UpstreamUnavailableError
from morningstar_mcp.upstream.client import _RenewingBearer

ADA = UpstreamCredentials(username="ada@example.com", password=SecretStr("s3cret"))
GRACE = UpstreamCredentials(username="grace@example.com", password=SecretStr("hopper"))
TOKEN = UpstreamToken(value=SecretStr("token-of-ada"), expires_at=0)


class Answers:
    """Answers each request with the next response, and keeps every request it got."""

    def __init__(self, *responses: httpx2.Response) -> None:
        self.responses: list[httpx2.Response] = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.responses.pop(0)


def issued(token: str = "token-of-ada") -> httpx2.Response:
    return httpx2.Response(200, json={"access_token": token, "token_type": "Bearer"})


INITIALIZED = {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-06-18"}}


def initialized(headers: dict[str, str] | None = None) -> httpx2.Response:
    return httpx2.Response(200, headers=headers, json=INITIALIZED)


@pytest.fixture
def settings(upstream_settings: UpstreamSettings) -> UpstreamSettings:
    """Three attempts that never sleep, whatever the fake upstream settings say."""
    retry = RetrySettings(max_attempts=3, max_wait_seconds=0, statuses=frozenset({429, 503}))
    return upstream_settings.model_copy(update={"retry": retry})


async def fetch_token(settings: UpstreamSettings, answers: Answers) -> UpstreamToken | None:
    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstream:
        return await upstream.fetch_token(ADA)


async def has_mcp_access(settings: UpstreamSettings, answers: Answers) -> bool:
    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstream:
        return await upstream.has_mcp_access(TOKEN)


async def test_swaps_the_username_and_password_for_a_token_that_lasts_an_hour(
    settings: UpstreamSettings,
) -> None:
    answers = Answers(issued())

    token = await fetch_token(settings, answers)

    sent = answers.requests[0]
    basic = base64.b64encode(b"ada@example.com:s3cret").decode()
    assert (sent.method, sent.url) == ("POST", "https://api.example.com/token/oauth")
    assert sent.headers["Authorization"] == f"Basic {basic}"
    assert token is not None
    assert token.value.get_secret_value() == "token-of-ada"
    assert TOKEN_SECONDS == 60 * 60


async def test_takes_a_token_sent_as_plain_text(settings: UpstreamSettings) -> None:
    token = await fetch_token(settings, Answers(httpx2.Response(200, text="token-of-ada\n")))

    assert token is not None
    assert token.value.get_secret_value() == "token-of-ada"


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refusal_means_wrong_credentials(settings: UpstreamSettings, status: int) -> None:
    assert await fetch_token(settings, Answers(httpx2.Response(status))) is None


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(200, html="<html>Sign in</html>"),
        httpx2.Response(200, json={"token_type": "Bearer"}),
        httpx2.Response(200, text="two words"),
        httpx2.Response(302, headers={"Location": "/login"}),
        httpx2.Response(500),
    ],
    ids=["a login page", "json without a token", "text that is no token", "a redirect", "500"],
)
async def test_an_answer_that_is_neither_a_token_nor_a_refusal_is_an_error(
    settings: UpstreamSettings, answer: httpx2.Response
) -> None:
    with pytest.raises(UpstreamError):
        await fetch_token(settings, Answers(answer))


async def test_retries_a_rate_limited_token_request(settings: UpstreamSettings) -> None:
    answers = Answers(httpx2.Response(429), issued())

    token = await fetch_token(settings, answers)

    assert token is not None
    assert len(answers.requests) == 2


async def test_neither_logs_nor_returns_the_error_body(
    settings: UpstreamSettings, caplog: pytest.LogCaptureFixture
) -> None:
    answers = Answers(httpx2.Response(400, text="account ada@example.com is locked"))

    with caplog.at_level(logging.WARNING), pytest.raises(UpstreamError) as raised:
        await fetch_token(settings, answers)

    assert "400 Bad Request for POST" in caplog.text
    assert "ada@example.com" not in str(raised.value)
    assert "ada@example.com" not in caplog.text


async def test_mcp_access_opens_a_session_with_the_token_and_closes_it(
    settings: UpstreamSettings,
) -> None:
    answers = Answers(
        initialized({"mcp-session-id": "session-1"}),
        httpx2.Response(204),
    )

    assert await has_mcp_access(settings, answers)
    initialize, close = answers.requests
    assert (initialize.method, initialize.url) == ("POST", "https://mcp.example.com/mcp")
    assert initialize.headers["Authorization"] == "Bearer token-of-ada"
    assert cast(dict[str, str], json.loads(initialize.content))["method"] == "initialize"
    assert (close.method, close.headers["mcp-session-id"]) == ("DELETE", "session-1")


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_token_has_no_mcp_access(settings: UpstreamSettings, status: int) -> None:
    assert not await has_mcp_access(settings, Answers(httpx2.Response(status)))


async def test_an_mcp_server_that_cannot_say_is_an_error(settings: UpstreamSettings) -> None:
    with pytest.raises(UpstreamError, match="502"):
        await has_mcp_access(settings, Answers(httpx2.Response(502)))


async def test_no_cookie_from_one_users_answers_reaches_morningstar_with_another_user(
    settings: UpstreamSettings,
) -> None:
    session = {"set-cookie": "session=of-ada; Path=/"}
    answers = Answers(
        httpx2.Response(200, headers=session, json={"access_token": "token-of-ada"}),
        initialized({**session, "mcp-session-id": "session-1"}),
        httpx2.Response(204),
        issued("token-of-grace"),
        initialized(),
    )

    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstream:
        ada = await upstream.fetch_token(ADA)
        assert ada is not None
        assert await upstream.has_mcp_access(ada)
        grace = await upstream.fetch_token(GRACE)
        assert grace is not None
        assert await upstream.has_mcp_access(grace)

    assert [request.headers.get("Cookie") for request in answers.requests] == [None] * 5


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(200, json={"access_token": "token\r\nX-Injected: yes"}),
        httpx2.Response(200, json={"access_token": "t" * 5000}),
        httpx2.Response(200, text="<html>Login</html>"),
        httpx2.Response(200, text="t\u00f6ken"),
    ],
    ids=["a header break", "too long", "a login page as text", "not ascii"],
)
async def test_a_token_that_cannot_be_sent_in_a_header_is_refused(
    settings: UpstreamSettings, answer: httpx2.Response
) -> None:
    with pytest.raises(UpstreamError, match="no usable token"):
        await fetch_token(settings, Answers(answer))


async def test_neither_logs_nor_returns_morningstars_reason_phrase(
    settings: UpstreamSettings, caplog: pytest.LogCaptureFixture
) -> None:
    answer = httpx2.Response(400, extensions={"reason_phrase": b"ada@example.com is locked"})

    with caplog.at_level(logging.WARNING), pytest.raises(UpstreamError) as raised:
        await fetch_token(settings, Answers(answer))

    assert str(raised.value) == "400 Bad Request for POST https://api.example.com/token/oauth"
    assert "ada@example.com" not in caplog.text


@pytest.mark.parametrize(
    ("answer", "unavailable"),
    [
        (httpx2.Response(400), False),
        (httpx2.Response(404), False),
        (httpx2.Response(500), True),
        (httpx2.Response(429), True),
    ],
    ids=["400", "404", "500", "429 after its retries"],
)
async def test_only_an_answer_that_never_came_counts_as_unavailable(
    settings: UpstreamSettings, *, answer: httpx2.Response, unavailable: bool
) -> None:
    with pytest.raises(UpstreamError) as raised:
        await fetch_token(settings, Answers(answer, answer, answer))

    assert isinstance(raised.value, UpstreamUnavailableError) is unavailable


async def test_an_unreachable_token_endpoint_is_unavailable(settings: UpstreamSettings) -> None:
    def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("All connection attempts failed", request=request)

    async with open_upstream(settings, httpx2.MockTransport(unreachable)) as upstream:
        with pytest.raises(UpstreamUnavailableError, match="^ConnectError$"):
            await upstream.fetch_token(ADA)


async def test_mcp_access_reads_the_first_event_of_a_stream(settings: UpstreamSettings) -> None:
    event = f"event: message\ndata: {json.dumps(INITIALIZED)}\n\n"
    answer = httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=event)

    assert await has_mcp_access(settings, Answers(answer))


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(200, html="<html>Welcome</html>"),
        httpx2.Response(200, json={"jsonrpc": "2.0", "id": 1, "error": {"code": -1}}),
        httpx2.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"pad": "x" * 70_000}}),
    ],
    ids=["a web page", "a JSON-RPC error", "too large an answer"],
)
async def test_an_answer_that_is_no_initialize_result_is_an_error(
    settings: UpstreamSettings, answer: httpx2.Response
) -> None:
    with pytest.raises(UpstreamError):
        await has_mcp_access(settings, Answers(answer))


async def test_a_stream_that_never_answers_ends_at_the_timeout(
    settings: UpstreamSettings,
) -> None:
    async def trickle() -> AsyncIterator[bytes]:
        while True:
            yield b": still here\n"
            await asyncio.sleep(0.05)

    answer = httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=trickle())
    quick = settings.model_copy(update={"timeout_seconds": 0.3})

    with pytest.raises(UpstreamUnavailableError, match="did not answer in time"):
        await has_mcp_access(quick, Answers(answer))


async def test_a_token_response_too_large_to_be_one_is_not_read_whole(
    settings: UpstreamSettings,
) -> None:
    async def endless() -> AsyncIterator[bytes]:
        yield b'{"access_token": "'
        while True:
            yield b"t" * 16_384

    answer = httpx2.Response(200, headers={"content-type": "application/json"}, content=endless())

    with pytest.raises(UpstreamError, match="too large a token response"):
        await fetch_token(settings, Answers(answer))


@pytest.mark.parametrize(
    "before",
    [": a comment\n\n", "id: 0\ndata:\n\n", "retry: 1000\n\n", "﻿"],
    ids=["a comment", "a priming event", "a retry delay", "a byte order mark"],
)
async def test_mcp_access_reads_the_first_event_that_carries_data(
    settings: UpstreamSettings, before: str
) -> None:
    stream = f"{before}event: message\r\ndata: {json.dumps(INITIALIZED)}\r\n\r\n"
    answer = httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    assert await has_mcp_access(settings, Answers(answer))


async def test_mcp_access_follows_a_redirect_on_the_same_origin(
    settings: UpstreamSettings,
) -> None:
    answers = Answers(
        httpx2.Response(307, headers={"Location": "/mcp/"}),
        initialized(),
    )

    assert await has_mcp_access(settings, answers)
    assert [str(request.url) for request in answers.requests] == [
        "https://mcp.example.com/mcp",
        "https://mcp.example.com/mcp/",
    ]
    assert answers.requests[1].headers["Authorization"] == "Bearer token-of-ada"


async def test_mcp_access_follows_no_redirect_to_another_origin(
    settings: UpstreamSettings,
) -> None:
    answers = Answers(httpx2.Response(307, headers={"Location": "https://elsewhere.example/mcp"}))

    with pytest.raises(UpstreamError, match="307"):
        await has_mcp_access(settings, answers)
    assert len(answers.requests) == 1


async def test_a_session_that_does_not_close_leaves_the_access_confirmed(
    settings: UpstreamSettings,
) -> None:
    async def answer(request: httpx2.Request) -> httpx2.Response:
        if request.method == "DELETE":
            await asyncio.sleep(5)
        return initialized({"mcp-session-id": "session-1"})

    quick = settings.model_copy(update={"timeout_seconds": 0.3})
    async with open_upstream(quick, httpx2.MockTransport(answer)) as upstream:
        assert await upstream.has_mcp_access(TOKEN)


async def test_a_late_refusal_of_a_token_already_renewed_retries_with_the_new_one() -> None:
    old = UpstreamToken(value=SecretStr("old"), expires_at=0)
    new = UpstreamToken(value=SecretStr("new"), expires_at=0)
    renewals: list[UpstreamToken] = []
    sign_outs: list[bool] = []

    async def renew(token: UpstreamToken) -> UpstreamToken:
        renewals.append(token)
        return new

    async def sign_out(_: UpstreamToken) -> None:
        sign_outs.append(True)

    bearer = _RenewingBearer(old, renew=renew, sign_out=sign_out)
    late = bearer.async_auth_flow(httpx2.Request("POST", "https://mcp.example.com/mcp"))
    first = bearer.async_auth_flow(httpx2.Request("POST", "https://mcp.example.com/mcp"))
    late_sent = (await anext(late)).headers["Authorization"]
    await anext(first)
    await first.asend(httpx2.Response(401))
    with pytest.raises(StopAsyncIteration):
        await first.asend(httpx2.Response(200))

    late_retried = (await late.asend(httpx2.Response(401))).headers["Authorization"]
    with pytest.raises(StopAsyncIteration):
        await late.asend(httpx2.Response(200))

    assert late_sent == "Bearer old"
    assert late_retried == "Bearer new"
    assert renewals == [old]
    assert sign_outs == []


@pytest.mark.parametrize(
    "before",
    [
        {"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info"}},
        {"jsonrpc": "2.0", "id": "server-1", "method": "ping"},
    ],
    ids=["a notification", "a request of the server's"],
)
async def test_mcp_access_reads_past_other_messages_to_the_initialize_answer(
    settings: UpstreamSettings, before: dict[str, object]
) -> None:
    stream = f"data: {json.dumps(before)}\n\ndata: {json.dumps(INITIALIZED)}\n\n"
    answer = httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    assert await has_mcp_access(settings, Answers(answer))


async def test_an_answer_to_another_request_is_no_initialize_answer(
    settings: UpstreamSettings,
) -> None:
    answer = httpx2.Response(200, json={**INITIALIZED, "id": 2})

    with pytest.raises(UpstreamError, match="no result"):
        await has_mcp_access(settings, Answers(answer))


async def test_mcp_access_reads_an_event_that_ends_in_carriage_returns(
    settings: UpstreamSettings,
) -> None:
    stream = f"data: {json.dumps(INITIALIZED)}\r\r"
    answer = httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    assert await has_mcp_access(settings, Answers(answer))
