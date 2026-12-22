from collections.abc import Callable
from collections.abc import Iterator
from collections.abc import Mapping
from collections.abc import Sequence
from typing import override

import httpx
import httpx2
import pydantic
import pytest
import requests
from fastmcp.exceptions import ToolError
from mcp_configs import ErrorDetailsPolicy
from mcp_configs import TraceExporter
from mcp_configs import TracingSettings
from opentelemetry import trace
from opentelemetry.instrumentation.httpx import HTTPX2ClientInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export import SpanExporter
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import ProxyTracerProvider
from opentelemetry.trace import SpanKind
from opentelemetry.trace import Status
from opentelemetry.trace import StatusCode

from mcp_observability import configure_tracing
from mcp_observability import tracing

_CANARY = "zq-canary-value"
_REDACT = ErrorDetailsPolicy.REDACT


@pytest.fixture(autouse=True)
def uninstrumented_http_clients() -> Iterator[None]:
    """`configure_tracing` instruments httpx, httpx2 and requests for the whole process."""
    yield
    for instrumentor in (
        HTTPXClientInstrumentor(),
        HTTPX2ClientInstrumentor(),
        RequestsInstrumentor(),
    ):
        if instrumentor.is_instrumented_by_opentelemetry:
            instrumentor.uninstrument()


def test_tracing_stays_off_when_the_settings_turn_it_off() -> None:
    settings = TracingSettings(traces_exporter=TraceExporter.NONE)

    assert not configure_tracing(
        settings, service_name="kiosk", service_version="1.0.0", error_details_policy=_REDACT
    )


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_a_console_exporter_installs_a_provider_named_after_the_service() -> None:
    settings = TracingSettings(traces_exporter=TraceExporter.CONSOLE)

    assert configure_tracing(
        settings, service_name="kiosk", service_version="1.0.0", error_details_policy=_REDACT
    )

    provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider)
    assert provider.resource.attributes["service.name"] == "kiosk"
    assert provider.resource.attributes["service.version"] == "1.0.0"


class RecordingExporter(SpanExporter):
    """Stands in for `OTLPSpanExporter`, keeping the endpoint it was given."""

    def __init__(self, *, endpoint: str | None = None) -> None:
        self.endpoint: str | None = endpoint

    @override
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return SpanExportResult.SUCCESS


def test_an_otlp_exporter_sends_to_the_endpoint_the_settings_resolve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The exporter reads only the process environment, so an endpoint from `.env` reaches it
    through the settings alone."""
    exporters: list[RecordingExporter] = []
    installed: list[trace.TracerProvider] = []

    def recording_exporter(*, endpoint: str | None = None) -> RecordingExporter:
        exporters.append(RecordingExporter(endpoint=endpoint))
        return exporters[-1]

    monkeypatch.setattr(tracing, "OTLPSpanExporter", recording_exporter)
    monkeypatch.setattr(trace, "get_tracer_provider", ProxyTracerProvider)
    monkeypatch.setattr(trace, "set_tracer_provider", installed.append)
    settings = TracingSettings(otlp_endpoint="http://collector:4318")

    assert configure_tracing(
        settings, service_name="kiosk", service_version="1.0.0", error_details_policy=_REDACT
    )

    assert [exporter.endpoint for exporter in exporters] == ["http://collector:4318/v1/traces"]


class Till(pydantic.BaseModel):
    label: str


def _tool_error() -> BaseException:
    try:
        raise ToolError(f"No till named {_CANARY}")
    except ToolError as error:
        return error


def _validation_error() -> BaseException:
    try:
        Till.model_validate({"label": {_CANARY: _CANARY}})
    except pydantic.ValidationError as error:
        return error
    raise AssertionError("valid")


def _chained_error() -> BaseException:
    try:
        try:
            raise KeyError(_CANARY)
        except KeyError as cause:
            raise RuntimeError(_CANARY) from cause
    except RuntimeError as error:
        return error


def _exported(provider: TracerProvider, error: BaseException) -> ReadableSpan:
    """A span that failed the way FastMCP records a tool's exception."""
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with provider.get_tracer("test").start_as_current_span(
        "tools/call sell", record_exception=False, set_status_on_exception=False
    ) as span:
        span.add_event("Till opened", {"till": 3})
        span.record_exception(error)
        span.set_status(Status(StatusCode.ERROR, str(error)))
    (exported,) = exporter.get_finished_spans()
    return exported


def _installed(monkeypatch: pytest.MonkeyPatch, policy: ErrorDetailsPolicy) -> TracerProvider:
    """`configure_tracing` on a provider installed before it, as a test harness does."""
    provider = TracerProvider()
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    settings = TracingSettings(traces_exporter=TraceExporter.NONE)
    configure_tracing(
        settings, service_name="kiosk", service_version="1.0.0", error_details_policy=policy
    )
    return provider


_ERRORS: list[Callable[[], BaseException]] = [_tool_error, _validation_error, _chained_error]


@pytest.mark.parametrize("error", _ERRORS)
def test_redact_keeps_the_exception_type_and_frames_but_no_text(
    monkeypatch: pytest.MonkeyPatch, error: Callable[[], BaseException]
) -> None:
    raised = error()

    span = _exported(_installed(monkeypatch, _REDACT), raised)

    (event,) = [event for event in span.events if event.name == "exception"]
    assert event.attributes is not None
    assert str(event.attributes["exception.type"]).endswith(type(raised).__qualname__)
    assert "exception.message" not in event.attributes
    assert "Traceback" in str(event.attributes["exception.stacktrace"])
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description is None
    assert _CANARY not in str(span.to_json())


def test_redact_keeps_the_other_events(monkeypatch: pytest.MonkeyPatch) -> None:
    span = _exported(_installed(monkeypatch, _REDACT), _tool_error())

    assert [event.name for event in span.events] == ["Till opened", "exception"]
    assert span.events[0].attributes == {"till": 3}


def test_redact_keeps_the_frames_and_types_of_a_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    span = _exported(_installed(monkeypatch, _REDACT), _chained_error())

    (event,) = [event for event in span.events if event.name == "exception"]
    assert event.attributes is not None
    stack = str(event.attributes["exception.stacktrace"])
    assert "\nKeyError\n" in stack
    assert "direct cause" in stack


@pytest.mark.parametrize("error", _ERRORS)
def test_disclose_keeps_the_exception_text(
    monkeypatch: pytest.MonkeyPatch, error: Callable[[], BaseException]
) -> None:
    span = _exported(_installed(monkeypatch, ErrorDetailsPolicy.DISCLOSE), error())

    assert _CANARY in str(span.to_json())
    assert span.status.description is not None


def test_configuring_twice_redacts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _installed(monkeypatch, _REDACT)
    settings = TracingSettings(traces_exporter=TraceExporter.NONE)

    configure_tracing(
        settings, service_name="kiosk", service_version="1.0.0", error_details_policy=_REDACT
    )

    processors = provider._active_span_processor._span_processors  # pyright: ignore[reportPrivateUsage]
    assert sum(isinstance(p, tracing.ErrorDetailsRedaction) for p in processors) == 1


_POLICIES = [_REDACT, ErrorDetailsPolicy.DISCLOSE]
_HEADERS = {
    "http.request.header.authorization": (f"Bearer {_CANARY}",),
    "http.response.header.set_cookie": (f"sid={_CANARY}",),
}


def _ended(
    provider: TracerProvider, kind: SpanKind, attributes: Mapping[str, str | tuple[str, ...]]
) -> ReadableSpan:
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with provider.get_tracer("test").start_as_current_span("GET", kind=kind, attributes=attributes):
        pass
    (exported,) = exporter.get_finished_spans()
    return exported


@pytest.mark.parametrize("policy", _POLICIES)
def test_an_outbound_span_keeps_only_the_scheme_and_host_of_its_url(
    monkeypatch: pytest.MonkeyPatch, policy: ErrorDetailsPolicy
) -> None:
    span = _ended(
        _installed(monkeypatch, policy),
        SpanKind.CLIENT,
        {
            "url.full": f"https://user:pw@graph.example:8443/users/{_CANARY}/drive?q={_CANARY}",
            "http.url": f"https://graph.example/users/{_CANARY}#{_CANARY}",
            "url.path": f"/users/{_CANARY}/drive",
            "url.query": f"q={_CANARY}",
            "url.fragment": _CANARY,
            "http.target": f"/users/{_CANARY}",
            "server.address": "graph.example",
            "http.request.method": "GET",
            **_HEADERS,
        },
    )

    assert span.attributes == {
        "url.full": "https://graph.example:8443",
        "http.url": "https://graph.example",
        "server.address": "graph.example",
        "http.request.method": "GET",
    }


def test_an_outbound_span_drops_a_url_without_a_host(monkeypatch: pytest.MonkeyPatch) -> None:
    span = _ended(
        _installed(monkeypatch, _REDACT), SpanKind.CLIENT, {"http.url": f"/users/{_CANARY}"}
    )

    assert span.attributes == {}


@pytest.mark.parametrize("policy", _POLICIES)
def test_any_other_span_keeps_the_path_but_not_the_query_of_its_url(
    monkeypatch: pytest.MonkeyPatch, policy: ErrorDetailsPolicy
) -> None:
    span = _ended(
        _installed(monkeypatch, policy),
        SpanKind.SERVER,
        {
            "url.full": f"https://kiosk.example/mcp?owner={_CANARY}",
            "url.query": f"owner={_CANARY}",
            "url.fragment": _CANARY,
            "http.url": f"https://kiosk.example/mcp#{_CANARY}",
            "http.target": f"/mcp?owner={_CANARY}",
            "url.path": "/mcp",
            **_HEADERS,
        },
    )

    assert span.attributes == {
        "url.full": "https://kiosk.example/mcp",
        "http.url": "https://kiosk.example/mcp",
        "http.target": "/mcp",
        "url.path": "/mcp",
    }


def test_redaction_leaves_a_span_without_urls_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    attributes = {"mcp.method.name": "tools/call", "note": "a ? and a # that are no URL"}

    span = _ended(_installed(monkeypatch, _REDACT), SpanKind.CLIENT, attributes)

    assert span.attributes == attributes


def test_disclose_keeps_an_outbound_error_but_not_the_query_it_quotes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _installed(monkeypatch, ErrorDetailsPolicy.DISCLOSE)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    error = ConnectionError(f"Max retries exceeded with url: /orders?owner={_CANARY} (refused)")
    with provider.get_tracer("test").start_as_current_span(
        "GET", kind=SpanKind.CLIENT, record_exception=False, set_status_on_exception=False
    ) as span:
        span.record_exception(error)
        span.set_status(Status(StatusCode.ERROR, str(error)))

    (exported,) = exporter.get_finished_spans()
    (event,) = exported.events
    assert event.attributes is not None
    assert event.attributes["exception.message"] == (
        "Max retries exceeded with url: /orders (refused)"
    )
    assert exported.status.description == "Max retries exceeded with url: /orders (refused)"
    assert _CANARY not in str(exported.to_json())


def test_configuring_twice_cleans_urls_once(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _installed(monkeypatch, ErrorDetailsPolicy.DISCLOSE)
    settings = TracingSettings(traces_exporter=TraceExporter.NONE)

    configure_tracing(
        settings, service_name="kiosk", service_version="1.0.0", error_details_policy=_REDACT
    )

    processors = provider._active_span_processor._span_processors  # pyright: ignore[reportPrivateUsage]
    assert sum(isinstance(p, tracing.UrlRedaction) for p in processors) == 1


# Nothing listens on the discard port, so every call fails fast, and its span still holds the URL.
_REFUSED_URL = f"http://127.0.0.1:9/orders/7?owner={_CANARY}#{_CANARY}"


def _call_with_httpx() -> None:
    with pytest.raises(httpx.TransportError):
        httpx.get(_REFUSED_URL)


def _call_with_httpx2() -> None:
    with pytest.raises(httpx2.TransportError):
        httpx2.get(_REFUSED_URL)


def _call_with_requests() -> None:
    with pytest.raises(requests.ConnectionError):
        requests.get(_REFUSED_URL, timeout=5)


_CLIENTS: list[Callable[[], None]] = [_call_with_httpx, _call_with_httpx2, _call_with_requests]


def _traced(monkeypatch: pytest.MonkeyPatch, policy: ErrorDetailsPolicy) -> InMemorySpanExporter:
    """`configure_tracing` with tracing on, on a provider installed before it, which keeps the
    test from installing a global one."""
    provider = TracerProvider()
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    settings = TracingSettings(otlp_endpoint="http://collector:4318")
    configure_tracing(
        settings, service_name="kiosk", service_version="1.0.0", error_details_policy=policy
    )
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return exporter


@pytest.mark.parametrize("policy", _POLICIES)
@pytest.mark.parametrize("call", _CLIENTS)
def test_an_outbound_call_gets_a_span_with_only_its_url_scheme_and_host(
    monkeypatch: pytest.MonkeyPatch, call: Callable[[], None], policy: ErrorDetailsPolicy
) -> None:
    exporter = _traced(monkeypatch, policy)

    call()

    (span,) = exporter.get_finished_spans()
    assert span.kind is SpanKind.CLIENT
    assert span.attributes is not None
    assert span.attributes["http.url"] == "http://127.0.0.1:9"
    assert "/orders" not in str(span.attributes)
    assert _CANARY not in str(span.to_json())


@pytest.mark.parametrize("call", _CLIENTS)
def test_configuring_twice_traces_an_outbound_call_once(
    monkeypatch: pytest.MonkeyPatch, call: Callable[[], None]
) -> None:
    exporter = _traced(monkeypatch, _REDACT)
    settings = TracingSettings(otlp_endpoint="http://collector:4318")
    configure_tracing(
        settings, service_name="kiosk", service_version="1.0.0", error_details_policy=_REDACT
    )

    call()

    assert len(exporter.get_finished_spans()) == 1


@pytest.mark.parametrize("call", _CLIENTS)
def test_tracing_off_leaves_an_outbound_call_untraced(
    monkeypatch: pytest.MonkeyPatch, call: Callable[[], None]
) -> None:
    provider = _installed(monkeypatch, _REDACT)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    call()

    assert exporter.get_finished_spans() == ()
