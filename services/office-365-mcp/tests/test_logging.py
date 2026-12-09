"""What every log line this service writes must and must not carry, asserted through the real
handler that `mcp_observability.configure_observability` installs, through `create_app`."""

import io
import json
import logging
import os
import pathlib
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import IO, Protocol, cast, override
from urllib.parse import urlsplit

import hpack
import httpx
import httpx2
import pytest
import respx
from azure.core.exceptions import ClientAuthenticationError, ServiceRequestError
from azure.core.pipeline.transport import AsyncHttpTransport, HttpRequest
from azure.core.rest import AsyncHttpResponse
from azure.identity.aio import OnBehalfOfCredential
from fastmcp.server.auth.providers.azure import AzureProvider
from fastmcp.server.dependencies import AccessToken
from mcp_configs import ErrorDetailsPolicy, LoggingSettings, LogLevel
from mcp_observability import PinoJsonFormatter
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from sse_starlette import EventSourceResponse
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.routing import Route
from starlette.testclient import TestClient

from office_365_mcp.app import create_app
from office_365_mcp.config import (
    AppConfig,
    DatabaseConfig,
    EntraConfig,
    SurfaceConfig,
    ToolsPreset,
)
from office_365_mcp.graph_client import GraphSettings, create_graph_transport, graph_client_for

_REDACTED = "[Redacted]"
_PUBLIC_BASE_URL = "https://office-365-mcp.example"
_TENANT_ID = "8a9c3c47-0f9e-4a24-9b1e-2f0d5c6b7a81"
_CLIENT_ID = "1f2e3d4c-5b6a-7988-9a0b-1c2d3e4f5061"
_ENTRA_HONEYPOT = "honeypot-entra-value"
_DATABASE_HONEYPOT = "honeypot-database-value"
_DATABASE_CONFIG = DatabaseConfig.model_validate(
    {"url": f"postgresql://user:{_DATABASE_HONEYPOT}@127.0.0.1:1/nope"}
)
_ENTRA_CONFIG = EntraConfig.model_validate(
    {"tenant_id": _TENANT_ID, "client_id": _CLIENT_ID, "client_secret": _ENTRA_HONEYPOT}
)

# Three base64url segments beginning `eyJ`, which is what every Entra and Graph JWT looks like.
_JWT = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJub2JvZHkifQ.c2lnbmF0dXJl"

# Two requests, two traces, different on purpose: that is the whole experiment (`test_tracing.py`).
_INITIALIZE_TRACE = "cc3333333333333333333333333333cc"
_TOOL_CALL_TRACE = "dd4444444444444444444444444444dd"
_INITIALIZE_TRACEPARENT = f"00-{_INITIALIZE_TRACE}-3333333333333333-01"
_TOOL_CALL_TRACEPARENT = f"00-{_TOOL_CALL_TRACE}-4444444444444444-01"


class _HttpResponse(Protocol):
    """`starlette.testclient` returns httpx responses this repo's type checking sees as partial."""

    @property
    def status_code(self) -> int: ...
    @property
    def headers(self) -> Mapping[str, str]: ...
    @property
    def text(self) -> str: ...


@dataclass(frozen=True)
class _Sink:
    stream: io.StringIO

    def lines(self) -> list[Mapping[str, object]]:
        return [
            cast("Mapping[str, object]", json.loads(line))
            for line in self.stream.getvalue().splitlines()
            if line.strip()
        ]

    def one(self) -> Mapping[str, object]:
        lines = self.lines()
        assert len(lines) == 1, f"expected exactly one line, got {len(lines)}: {lines}"
        return lines[0]


def _logging_settings(
    level: LogLevel,
    *,
    library_log_levels: Mapping[str, LogLevel] | None = None,
    error_details_policy: ErrorDetailsPolicy = ErrorDetailsPolicy.REDACT,
) -> LoggingSettings:
    """Built without reading the environment or `.env`, which could change the levels under test."""
    return LoggingSettings.model_construct(
        log_level=level,
        library_log_levels=dict(library_log_levels or {}),
        error_details_policy=error_details_policy,
    )


def _configure_app(
    settings: LoggingSettings, *, database_config: DatabaseConfig = _DATABASE_CONFIG
) -> None:
    """Logging as `create_app` sets it up, with this deployment's secrets."""
    _ = create_app(
        config=AppConfig.model_validate({"public_base_url": _PUBLIC_BASE_URL}),
        database_config=database_config,
        entra_config=_ENTRA_CONFIG,
        surface_config=SurfaceConfig.model_validate({"tools_preset": ToolsPreset.TEAMS}),
        logging_settings=settings,
    )


def _configure(
    level: LogLevel = LogLevel.INFO,
    *,
    library_log_levels: Mapping[str, LogLevel] | None = None,
    error_details_policy: ErrorDetailsPolicy = ErrorDetailsPolicy.REDACT,
) -> None:
    _configure_app(
        _logging_settings(
            level,
            library_log_levels=library_log_levels,
            error_details_policy=error_details_policy,
        ),
        database_config=_DATABASE_CONFIG,
    )


def _pino_handler() -> logging.Handler:
    handlers = [
        handler
        for handler in logging.getLogger().handlers
        if isinstance(handler.formatter, PinoJsonFormatter)
    ]
    assert len(handlers) == 1, f"expected one pino handler, found {len(handlers)}"
    return handlers[0]


@pytest.fixture
def sink() -> Iterator[_Sink]:
    """Restores the stream rather than the handler: removing the handler would leave a later
    `create_app` in this session with none to reinstall."""
    _configure()
    stream_handler = cast("logging.StreamHandler[IO[str]]", _pino_handler())
    stream = io.StringIO()
    previous = stream_handler.setStream(stream)
    try:
        yield _Sink(stream=stream)
    finally:
        if previous is not None:
            _ = stream_handler.setStream(previous)
        _configure()


def _assert_debug_reaches_the_sink(sink: _Sink) -> None:
    """Guards a DEBUG test: if this service's own DEBUG line is not written, nothing is proved."""
    logging.getLogger("office_365_mcp.control").debug("debug control")
    assert any(line.get("msg") == "debug control" for line in sink.lines()), sink.lines()
    _ = sink.stream.truncate(0)
    _ = sink.stream.seek(0)


def _log(message: str, *args: object, **extra: object) -> None:
    logging.getLogger("some.vendor.module").info(message, *args, extra=extra or None)


class TestNothingSecretReachesTheLog:
    def test_the_entra_client_secret_is_redacted(self, sink: _Sink) -> None:
        _log("token request", body=f"client_id={_CLIENT_ID}&assertion_value={_ENTRA_HONEYPOT}")

        assert sink.one()["body"] == f"client_id={_CLIENT_ID}&assertion_value={_REDACTED}"

    def test_a_database_password_in_the_dsn_query_is_redacted(self) -> None:
        honeypot = "honeypot-query-value"
        stream = io.StringIO()
        _configure_app(
            _logging_settings(LogLevel.INFO),
            database_config=DatabaseConfig.model_validate(
                {"url": f"postgresql://user@127.0.0.1:1/nope?password={honeypot}"}
            ),
        )
        stream_handler = cast("logging.StreamHandler[IO[str]]", _pino_handler())
        previous = stream_handler.setStream(stream)
        try:
            _log("store unreachable: %s", f"password {honeypot} rejected")
        finally:
            if previous is not None:
                _ = stream_handler.setStream(previous)
            _configure()

        line = cast("Mapping[str, object]", json.loads(stream.getvalue()))
        assert line["msg"] == f"store unreachable: password {_REDACTED} rejected"

    def test_a_database_password_given_on_its_own_is_redacted(self) -> None:
        honeypot = "honeypot-part-value"
        stream = io.StringIO()
        _configure_app(
            _logging_settings(LogLevel.INFO),
            database_config=DatabaseConfig.model_validate(
                {"host": "[db", "name": "office", "user": "office", "password": honeypot}
            ),
        )
        stream_handler = cast("logging.StreamHandler[IO[str]]", _pino_handler())
        previous = stream_handler.setStream(stream)
        try:
            _log("store unreachable: %s", f"password {honeypot} rejected")
        finally:
            if previous is not None:
                _ = stream_handler.setStream(previous)
            _configure()

        line = cast("Mapping[str, object]", json.loads(stream.getvalue()))
        assert line["msg"] == f"store unreachable: password {_REDACTED} rejected"

    def test_the_database_password_is_redacted(self, sink: _Sink) -> None:
        _log("store unreachable: %s", f"password {_DATABASE_HONEYPOT} rejected")

        assert sink.one()["msg"] == f"store unreachable: password {_REDACTED} rejected"

    def test_a_bearer_token_under_an_innocent_name_is_redacted(self, sink: _Sink) -> None:
        _log("outbound", header=f"Bearer {_JWT}")

        assert sink.one()["header"] == f"Bearer {_REDACTED}"

    def test_a_bare_jwt_is_redacted(self, sink: _Sink) -> None:
        _log("assertion", value=f"user_assertion={_JWT}")

        assert _JWT not in sink.stream.getvalue()

    def test_a_token_interpolated_into_the_message_is_redacted(self, sink: _Sink) -> None:
        _log("exchanging %s", _JWT)

        assert sink.one()["msg"] == f"exchanging {_REDACTED}"

    @pytest.mark.parametrize(
        "query", ["access_token=opaque-query-secret", "api-key=opaque-query-secret"]
    )
    def test_a_credential_in_a_query_string_is_redacted(self, sink: _Sink, query: str) -> None:
        _log("GET /callback?%s", query)

        assert "opaque-query-secret" not in sink.stream.getvalue()

    @pytest.mark.parametrize("name", ["code", "Code", "%63ode", "%43ode", "%63%6F%64%65"])
    def test_an_oauth_code_in_a_callback_url_is_redacted(self, sink: _Sink, name: str) -> None:
        _log(f'"GET /auth/callback?{name}=honeypot-oauth-code&state=abc HTTP/1.1" 302')

        assert sink.one()["msg"] == (
            f'"GET /auth/callback?{name}={_REDACTED}&state={_REDACTED} HTTP/1.1" 302'
        )

    @pytest.mark.parametrize("name", ["login_hint", "login%5Fhint", "%6Cogin_hint", "loginHint"])
    def test_a_sign_in_hint_in_an_authorize_url_is_redacted(self, sink: _Sink, name: str) -> None:
        _log(f'"GET /authorize?client_id=abc&{name}=ada%40contoso.example HTTP/1.1" 302')

        assert sink.one()["msg"] == (
            f'"GET /authorize?client_id={_REDACTED}&{name}={_REDACTED} HTTP/1.1" 302'
        )

    @pytest.mark.parametrize(
        "query",
        [
            "api%2Dkey=honeypot-value",
            "API%2dKEY=honeypot-value",
            "c%6Fde=honeypot-value",
            "graph_access%5Ftoken=honeypot-value",
            "x_auth=honeypot-value",
            "client%5Fsecret=honeypot-value",
            "token%26suffix=honeypot-value",
        ],
    )
    def test_a_credential_under_an_encoded_or_compound_name_is_redacted(
        self, sink: _Sink, query: str
    ) -> None:
        name = query.split("=")[0]
        _log("GET /nope?a=1&%s HTTP/1.1", query)

        assert sink.one()["msg"] == f"GET /nope?a={_REDACTED}&{name}={_REDACTED} HTTP/1.1"

    def test_a_credential_in_an_encoded_query_is_redacted(self, sink: _Sink) -> None:
        _log("redirect=https%3A%2F%2Fexample%3Fapi%2Dkey%3Dhoneypot-value%26next%3D1")

        assert sink.one()["msg"] == (
            f"redirect=https%3A%2F%2Fexample%3Fapi%2Dkey%3D{_REDACTED}%26next%3D{_REDACTED}"
        )

    @pytest.mark.parametrize(
        "line", ["GET /?" + "a" * 50_000, "GET /?" + "&a%41" * 20_000, "?" + "token" * 20_000]
    )
    def test_a_hostile_query_is_redacted_in_linear_time(self, sink: _Sink, line: str) -> None:
        started = time.monotonic()
        _log("%s", line)

        assert time.monotonic() - started < 2.0
        assert sink.one()

    def test_an_apostrophe_does_not_end_a_sign_in_hint(self, sink: _Sink) -> None:
        _log("GET /authorize?login_hint=o'neil@contoso.example HTTP/1.1")

        assert sink.one()["msg"] == f"GET /authorize?login_hint={_REDACTED} HTTP/1.1"

    def test_a_percent_encoded_state_is_redacted(self, sink: _Sink) -> None:
        _log('"GET /auth/callback?%73tate=honeypot-state HTTP/1.1" 302')

        assert sink.one()["msg"] == f'"GET /auth/callback?%73tate={_REDACTED} HTTP/1.1" 302'

    @pytest.mark.parametrize("query", ["postcode=8001", "error_code=AADSTS65001"])
    def test_a_form_parameter_that_merely_ends_in_code_is_kept(
        self, sink: _Sink, query: str
    ) -> None:
        _log("Posted grant_type=refresh&%s", query)

        assert sink.one()["msg"] == f"Posted grant_type=refresh&{query}"

    def test_every_value_of_a_url_query_is_redacted(self, sink: _Sink) -> None:
        _log("GET /search?postcode=8001&error_code=AADSTS65001")

        assert sink.one()["msg"] == f"GET /search?postcode={_REDACTED}&error_code={_REDACTED}"

    def test_a_password_in_a_url_is_redacted(self, sink: _Sink) -> None:
        _log("unreachable", dsn="postgresql://office:hunter2@db.internal:5432/office")

        assert sink.one()["dsn"] == f"postgresql://office:{_REDACTED}@db.internal:5432/office"


class TestNoExceptionTextReachesTheLog:
    """`ERROR_DETAILS_POLICY` defaults to `redact`: an exception's message can quote what the
    model sent or what Graph returned."""

    def test_an_exception_message_is_not_logged(self, sink: _Sink) -> None:
        message = "honeytoken-exception-message"
        try:
            raise ConnectionRefusedError(message)
        except ConnectionRefusedError:
            logging.getLogger("some.vendor.module").exception("store unreachable")

        line = sink.one()
        assert message not in sink.stream.getvalue()
        assert line["error_type"] == "ConnectionRefusedError"

    @pytest.mark.parametrize("level", [LogLevel.INFO, LogLevel.DEBUG])
    @pytest.mark.parametrize(
        ("tool", "arguments", "failed_field"),
        [
            (
                "get_me",
                {"query": "honeytoken-rejected-argument"},
                "query (unexpected_keyword_argument, got str)",
            ),
            (
                "teams_search_messages",
                {"query": "budget", "size": "honeytoken-rejected-argument"},
                "size (int_parsing, got str)",
            ),
        ],
    )
    def test_a_rejected_tool_argument_is_not_logged(
        self,
        sink: _Sink,
        level: LogLevel,
        tool: str,
        arguments: Mapping[str, str],
        failed_field: str,
    ) -> None:
        app = _app(level)
        if level is LogLevel.DEBUG:
            _assert_debug_reaches_the_sink(sink)

        lines = _drive_a_tool_call(app, sink, tool, arguments)

        failed = [line for line in lines if line.get("msg") == "Tool call failed"]
        assert len(failed) == 1, "the call was not refused"
        assert failed[0]["failed_fields"] == [failed_field], failed
        assert "honeytoken-rejected-argument" not in sink.stream.getvalue()


class TestNoLineLeavesByAnotherDoor:
    @pytest.mark.usefixtures("sink")
    def test_no_logger_keeps_its_own_way_out(self) -> None:
        """A logger with handlers of its own and `propagate = False` bypasses the formatter and
        the redaction. FastMCP configures itself that way at import time."""
        registry = cast("Mapping[str, object]", logging.Logger.manager.loggerDict)
        escaping = [
            name
            for name, logger in registry.items()
            if isinstance(logger, logging.Logger) and logger.handlers and not logger.propagate
        ]

        assert not escaping, f"these loggers bypass the pino handler entirely: {escaping}"

    def test_a_fastmcp_line_arrives_as_pino_json(self, sink: _Sink) -> None:
        logging.getLogger("fastmcp.server.auth").warning("using %s", f"Bearer {_JWT}")

        line = sink.one()
        assert line["context"] == "fastmcp.server.auth"
        assert line["msg"] == f"using Bearer {_REDACTED}"


async def _a_graph_search() -> str:
    url = "https://graph.microsoft.com/v1.0/users/alice%40contoso.example/messages?$search=%22severance%22"
    client = graph_client_for(create_graph_transport(GraphSettings()), "synthetic")
    with respx.mock() as router:
        route = router.get(host="graph.microsoft.com").respond(json={"value": []})
        _ = await client.me.messages.with_url(url).get()
    assert route.called
    return url


async def _a_fastmcp_upstream_call() -> str:
    url = f"https://login.microsoftonline.com/{_TENANT_ID}/discovery/v2.0/keys?appid={_CLIENT_ID}"
    transport = httpx2.MockTransport(lambda _request: httpx2.Response(200, json={"keys": []}))
    async with httpx2.AsyncClient(transport=transport) as client:
        response = await client.get(url)
    assert response.status_code == 200
    return url


class _UnreachableTransport(AsyncHttpTransport[HttpRequest, AsyncHttpResponse]):
    def __init__(self) -> None:
        self.sent: list[str] = []

    @override
    async def send(self, request: HttpRequest, **kwargs: object) -> AsyncHttpResponse:
        self.sent = [*self.sent, request.url]
        raise ServiceRequestError("unreachable")

    @override
    async def open(self) -> None:
        pass

    @override
    async def close(self) -> None:
        pass

    @override
    async def __aexit__(self, *args: object) -> None:
        pass


async def _an_on_behalf_of_exchange() -> str:
    transport = _UnreachableTransport()
    credential = OnBehalfOfCredential(
        tenant_id=_TENANT_ID,
        client_id=_CLIENT_ID,
        client_secret="synthetic",
        user_assertion=_JWT,
        transport=transport,
        retry_total=0,
    )
    async with credential:
        with pytest.raises(ServiceRequestError):
            _ = await credential.get_token("https://graph.microsoft.com/.default")
    assert transport.sent
    return transport.sent[0]


class TestNoOutboundRequestUrlReachesTheLog:
    @pytest.mark.parametrize("level", [LogLevel.INFO, LogLevel.DEBUG])
    @pytest.mark.parametrize(
        "send", [_a_graph_search, _a_fastmcp_upstream_call, _an_on_behalf_of_exchange]
    )
    async def test_the_request_url_is_not_logged(
        self, sink: _Sink, level: LogLevel, send: Callable[[], Awaitable[str]]
    ) -> None:
        _configure(level)
        if level is LogLevel.DEBUG:
            _assert_debug_reaches_the_sink(sink)

        url = await send()

        host = urlsplit(url).hostname
        assert host is not None
        written = sink.stream.getvalue()
        assert host not in written, f"a line carries {url}: {written}"


class TestNoPayloadReachesTheLogAtDebug:
    """At `LOG_LEVEL=debug`, no tool result, request header or tool argument gets into the log."""

    @pytest.fixture
    def debug_sink(self, sink: _Sink) -> _Sink:
        _configure(LogLevel.DEBUG)
        _assert_debug_reaches_the_sink(sink)
        return sink

    @pytest.mark.parametrize(
        "library_log_levels",
        [{}, {"sse_starlette": LogLevel.DEBUG}, {"sse_starlette.sse": LogLevel.DEBUG}],
    )
    def test_an_sse_event_body_is_not_logged(
        self, sink: _Sink, library_log_levels: Mapping[str, LogLevel]
    ) -> None:
        _configure(LogLevel.DEBUG, library_log_levels=library_log_levels)
        _assert_debug_reaches_the_sink(sink)
        tool_result = "honeytoken-teams-chat-topic"

        async def events() -> AsyncIterator[dict[str, str]]:
            yield {"data": tool_result}

        async def stream(_: Request) -> EventSourceResponse:
            return EventSourceResponse(events())

        with TestClient(Starlette(routes=[Route("/sse", stream)])) as client:
            response = cast("_HttpResponse", client.get("/sse"))

        assert tool_result in response.text
        assert tool_result not in sink.stream.getvalue()

    def test_an_http2_header_block_is_not_logged(self, debug_sink: _Sink) -> None:
        mailbox = "honeytoken-mailbox@contoso.example"
        block = hpack.Encoder().encode([(":path", f"/v1.0/users/{mailbox}/messages")])

        _ = hpack.Decoder().decode(block)

        assert mailbox not in debug_sink.stream.getvalue()

    def test_a_tool_call_argument_is_not_logged(self, sink: _Sink) -> None:
        search_term = "honeytoken-search-term"

        app = _app(LogLevel.DEBUG)
        _assert_debug_reaches_the_sink(sink)

        lines = _drive_a_tool_call(app, sink, "teams_search_messages", {"query": search_term})

        started = next(line for line in lines if line.get("msg") == "Tool call started")
        assert started["argument_names"] == ["query"], started
        assert search_term not in sink.stream.getvalue()

    @pytest.mark.usefixtures("debug_sink")
    @pytest.mark.parametrize("name", ["hpack", "httpcore", "sse_starlette"])
    def test_the_payload_logger_stays_at_warning(self, name: str) -> None:
        assert logging.getLogger(name).getEffectiveLevel() == logging.WARNING


class TestTheToolCallIsLoggedInItsOwnTrace:
    def test_every_line_about_the_tool_call_is_in_the_tool_call_trace(
        self, lines: Sequence[Mapping[str, object]]
    ) -> None:
        lifecycle = [
            line for line in lines if line.get("msg") in {"Tool call started", "Tool call failed"}
        ]
        assert sorted(cast("str", line["msg"]) for line in lifecycle) == [
            "Tool call failed",
            "Tool call started",
        ], lines
        for line in lifecycle:
            assert line.get("tool") == "get_me", line
            assert line.get("trace_id") == _TOOL_CALL_TRACE, line

    def test_no_other_line_reports_the_tool_call(
        self, lines: Sequence[Mapping[str, object]]
    ) -> None:
        assert not [line for line in lines if line.get("kind") == "tool"], lines


class TestABootedServerHonoursTheLogContract:
    """The chart labels the pod `logging.unique.app/format: pino-json` and the pipeline reads
    stderr, so a plain-text line, or any line at all on stdout, is lost."""

    def test_nothing_is_written_to_stdout(self, booted: _BootedServer) -> None:
        assert booted.stdout == "", f"uvicorn wrote to stdout: {booted.stdout!r}"

    def test_every_line_is_pino_json(self, booted: _BootedServer) -> None:
        for line in booted.stderr.splitlines():
            fields = cast("Mapping[str, object]", json.loads(line))
            assert isinstance(fields, dict), line
            assert {"level", "time", "msg", "context"} <= set(fields), line

    def test_uvicorns_own_lifecycle_lines_are_in_it(self, booted: _BootedServer) -> None:
        contexts = {line["context"] for line in booted.lines}

        assert "uvicorn.error" in contexts, sorted(cast("set[str]", contexts))

    def test_the_access_line_is_in_it(self, booted: _BootedServer) -> None:
        access = [line for line in booted.lines if line["context"] == "uvicorn.access"]

        assert access, "no access line was logged as pino-json"
        assert any("/nope" in cast("str", line["msg"]) for line in access), [
            line["msg"] for line in access
        ]

    def test_the_access_line_carries_no_credential(self, booted: _BootedServer) -> None:
        assert "opaque-query-secret" not in booted.stderr
        access = [
            cast("str", line["msg"])
            for line in booted.lines
            if line["context"] == "uvicorn.access" and "/nope" in cast("str", line["msg"])
        ]
        assert any(f"api-key={_REDACTED}" in message for message in access), access

    def test_the_probes_own_access_line_is_quiet(self, booted: _BootedServer) -> None:
        assert not [
            line
            for line in booted.lines
            if line["context"] == "uvicorn.access" and "/probe" in cast("str", line["msg"])
        ]


def _install_tracer_provider() -> None:
    """The tracer provider is process-wide and can be set only once, so this reuses whichever
    provider is in play, the same shape `test_tracing.py` uses."""
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        trace.set_tracer_provider(TracerProvider())


@pytest.fixture(autouse=True)
def entra(monkeypatch: pytest.MonkeyPatch) -> None:
    """The exchange is refused rather than stubbed: a tool call must not reach the network, and a
    refused exchange still produces the whole set of log lines.
    """

    async def verify_token(_self: AzureProvider, token: str) -> AccessToken:
        return AccessToken(token=token, client_id=_CLIENT_ID, scopes=["access_as_user"])

    async def get_obo_credential(_self: AzureProvider, *, user_assertion: str) -> object:
        assert user_assertion, "the exchange was attempted without the caller's token"
        raise ClientAuthenticationError("AADSTS65001: the user has not consented")

    monkeypatch.setattr(AzureProvider, "verify_token", verify_token)
    monkeypatch.setattr(AzureProvider, "get_obo_credential", get_obo_credential)


def _app(
    log_level: LogLevel = LogLevel.INFO,
    *,
    error_details_policy: ErrorDetailsPolicy = ErrorDetailsPolicy.REDACT,
) -> Starlette:
    """Nothing here reaches Postgres, so the URL only has to parse."""
    return create_app(
        config=AppConfig.model_validate({"public_base_url": _PUBLIC_BASE_URL}),
        database_config=_DATABASE_CONFIG,
        entra_config=_ENTRA_CONFIG,
        surface_config=SurfaceConfig.model_validate({"tools_preset": ToolsPreset.TEAMS}),
        logging_settings=_logging_settings(log_level, error_details_policy=error_details_policy),
    )


def _headers(traceparent: str, session: str | None = None) -> dict[str, str]:
    headers = {
        "accept": "application/json, text/event-stream",
        "content-type": "application/json",
        "authorization": "Bearer synthetic-entra-access-token",
        "traceparent": traceparent,
    }
    if session is not None:
        headers["mcp-session-id"] = session
    return headers


def _drive_a_tool_call(
    app: Starlette, sink: _Sink, tool: str = "get_me", arguments: Mapping[str, str] | None = None
) -> list[Mapping[str, object]]:
    """One MCP session over HTTP: initialize, then `tools/call` under a *different* trace."""
    _install_tracer_provider()
    with TestClient(app) as client:
        # Cleared after the lifespan, so the startup manifest is not read as one of these lines.
        _ = sink.stream.truncate(0)
        _ = sink.stream.seek(0)

        initialize = cast(
            "_HttpResponse",
            client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "clientInfo": {"name": "test", "version": "1"},
                    },
                },
                headers=_headers(_INITIALIZE_TRACEPARENT),
            ),
        )
        assert initialize.status_code == 200, "initialize was refused"
        session = initialize.headers["mcp-session-id"]

        # Trap: post to "/mcp" and not to "/mcp/". The trailing slash redirects.
        called = cast(
            "_HttpResponse",
            client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": tool, "arguments": dict(arguments or {})},
                },
                headers=_headers(_TOOL_CALL_TRACEPARENT, session),
            ),
        )
        assert called.status_code == 200, "the tool call was refused by the transport"

    return sink.lines()


@pytest.fixture
def lines(sink: _Sink) -> list[Mapping[str, object]]:
    return _drive_a_tool_call(_app(), sink)


@dataclass(frozen=True)
class _BootedServer:
    stdout: str
    stderr: str

    @property
    def lines(self) -> list[Mapping[str, object]]:
        return [
            cast("Mapping[str, object]", json.loads(line))
            for line in self.stderr.splitlines()
            if line.strip()
        ]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return cast("tuple[str, int]", probe.getsockname())[1]


@pytest.fixture(scope="module")
def booted(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BootedServer]:
    """Run from an empty directory, because `main.py` calls `load_dotenv()` and a developer's
    `.env` would otherwise decide this test's configuration.
    """
    port = _free_port()
    source_root = pathlib.Path(__file__).parent.parent / "src"
    environment = {
        **{
            name: value
            for name, value in os.environ.items()
            if name.upper() not in {"LIBRARY_LOG_LEVELS", "ERROR_DETAILS_POLICY"}
        },
        "PYTHONPATH": str(source_root),
        "PYTHONUNBUFFERED": "1",
        "APP_ENV": "development",
        "PORT": str(port),
        "PUBLIC_BASE_URL": f"http://127.0.0.1:{port}",
        "LOG_LEVEL": "info",
        "DB_URL": "postgresql://office:hunter2@127.0.0.1:1/nope",
        "ENTRA_TENANT_ID": _TENANT_ID,
        "ENTRA_CLIENT_ID": _CLIENT_ID,
        "ENTRA_CLIENT_SECRET": "s3cr3t",
        "TOOLS_PRESET": ToolsPreset.TEAMS.value,
    }
    server = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "office_365_mcp.main"],
        cwd=tmp_path_factory.mktemp("booted"),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        _wait_until_up(server, f"{base}/probe")
        _ = httpx.get(f"{base}/probe", timeout=5)
        _ = httpx.get(f"{base}/nope?api-key=opaque-query-secret", timeout=5)
    finally:
        server.terminate()
        stdout, stderr = server.communicate(timeout=30)

    yield _BootedServer(stdout=stdout, stderr=stderr)


def _wait_until_up(server: subprocess.Popen[str], probe: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server.poll() is not None:
            stdout, stderr = server.communicate()
            raise AssertionError(f"the server exited before it served:\n{stderr}\n{stdout}")
        try:
            if httpx.get(probe, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise AssertionError(f"{probe} never answered")
