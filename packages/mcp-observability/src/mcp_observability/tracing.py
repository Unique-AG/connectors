import re
import weakref
from typing import cast
from typing import override

from mcp_configs import ErrorDetailsPolicy
from mcp_configs import TraceExporter
from mcp_configs import TracingSettings
from opentelemetry import context
from opentelemetry import propagate
from opentelemetry import trace
from opentelemetry.attributes import BoundedAttributes
from opentelemetry.baggage.propagation import W3CBaggagePropagator
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.httpx import HTTPX2ClientInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.instrumentor import BaseInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.propagate import set_global_textmap
from opentelemetry.propagators.composite import CompositePropagator
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event
from opentelemetry.sdk.trace import Span
from opentelemetry.sdk.trace import SpanProcessor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.export import ConsoleSpanExporter
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.util import BoundedList
from opentelemetry.trace import ProxyTracerProvider
from opentelemetry.trace import SpanKind
from opentelemetry.trace import Status
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from starlette.datastructures import Headers
from starlette.types import ASGIApp
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

from mcp_observability.stacktrace import scrub_stacktrace

_redacted_providers: weakref.WeakSet[TracerProvider] = weakref.WeakSet()
_url_redacted_providers: weakref.WeakSet[TracerProvider] = weakref.WeakSet()

# The span attributes that hold a URL, in the old and the stable HTTP semantic conventions.
_URL_ATTRIBUTES = frozenset({"url.full", "http.url", "http.target"})
_DROPPED_ATTRIBUTES = frozenset({"url.query", "url.fragment"})
_DROPPED_PREFIXES = ("http.request.header.", "http.response.header.")
# An outbound call's path can name a user or a file, as a Graph drive item's does.
_DROPPED_OUTBOUND_ATTRIBUTES = frozenset({"url.path", "http.target"})
_QUERY_IN_TEXT = re.compile(r"[?#][^\s'\"<>]*")


def configure_tracing(
    settings: TracingSettings,
    *,
    service_name: str,
    service_version: str,
    error_details_policy: ErrorDetailsPolicy,
) -> bool:
    """Install the trace provider `settings` asks for, propagate W3C trace context and baggage,
    and trace every outbound httpx, httpx2 and requests call. False when tracing is off. Leaves a
    provider installed before it in place.

    Every span the provider exports, one installed before this included, is cleaned by
    `UrlRedaction`. Unless `error_details_policy` discloses them, it loses its exception messages
    and status description too.
    """
    enabled = settings.exporter is not TraceExporter.NONE
    if enabled and isinstance(trace.get_tracer_provider(), ProxyTracerProvider):
        _install_provider(settings, service_name=service_name, service_version=service_version)
    provider = trace.get_tracer_provider()
    if isinstance(provider, TracerProvider):
        if provider not in _url_redacted_providers:
            provider.add_span_processor(UrlRedaction())
            _url_redacted_providers.add(provider)
        if (
            error_details_policy is ErrorDetailsPolicy.REDACT
            and provider not in _redacted_providers
        ):
            provider.add_span_processor(ErrorDetailsRedaction())
            _redacted_providers.add(provider)
    if enabled:
        _instrument_http_clients()
    return enabled


def _instrument_http_clients() -> None:
    """A span for every outbound HTTP call, so a slow tool call shows which upstream it waited
    on. httpx2 is what the MCP SDK and the generated OpenAPI clients use."""
    instrumentors: list[BaseInstrumentor] = [
        HTTPXClientInstrumentor(),
        HTTPX2ClientInstrumentor(),
        RequestsInstrumentor(),
    ]
    for instrumentor in instrumentors:
        if not instrumentor.is_instrumented_by_opentelemetry:
            instrumentor.instrument()


class TraceContextMiddleware:
    """ASGI middleware that continues the trace of an HTTP request's `traceparent` and `tracestate`
    headers, so the spans and log lines of its MCP calls join the caller's trace. FastMCP reads
    trace context only from a JSON-RPC request's `_meta`. List it first."""

    def __init__(self, app: ASGIApp) -> None:
        self._app: ASGIApp = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = Headers(scope=scope) if scope["type"] == "http" else None
        if headers is None or "traceparent" not in headers:
            await self._app(scope, receive, send)
            return
        carrier = {
            "traceparent": headers["traceparent"],
            "tracestate": ",".join(headers.getlist("tracestate")),
        }
        token = context.attach(propagate.extract(carrier))
        try:
            await self._app(scope, receive, send)
        finally:
            context.detach(token)


class ErrorDetailsRedaction(SpanProcessor):
    """Cuts exception messages out of a span's events and status before export. The span has
    ended by then, so only its private `_status` and `_events` can still be replaced."""

    @override
    def _on_ending(self, span: Span) -> None:
        events = cast("BoundedList[Event]", span._events)  # pyright: ignore[reportPrivateUsage]
        # Unbounded: the span's event limit already applied to what it holds.
        redacted = cast("BoundedList[Event]", BoundedList(None))
        redacted.extend([_redacted(event) for event in events])
        span._events = redacted  # pyright: ignore[reportPrivateUsage]
        if span.status.description is not None:
            span._status = Status(span.status.status_code)  # pyright: ignore[reportPrivateUsage]


class UrlRedaction(SpanProcessor):
    """Cleans a span's URLs before export. An outbound call's span keeps only the scheme and host
    of its URL, and its error text loses every query and fragment whatever the error-details
    policy. Any other span keeps a URL's path but not its query or fragment. No span keeps the
    query, fragment or header attributes. OpenTelemetry itself redacts only a URL's credentials
    and a few known secret parameters. The span has ended by then, so only its private
    `_attributes`, `_events` and `_status` can still be replaced."""

    @override
    def _on_ending(self, span: Span) -> None:
        outbound = span.kind is SpanKind.CLIENT
        attributes = span._attributes  # pyright: ignore[reportPrivateUsage]
        if any(key in _URL_ATTRIBUTES or _dropped(key, outbound=outbound) for key in attributes):
            cleaned = {
                key: _cleaned_url(value, outbound=outbound)
                if key in _URL_ATTRIBUTES and isinstance(value, str)
                else value
                for key, value in attributes.items()
                if not _dropped(key, outbound=outbound)
            }
            # Unbounded: the span's attribute limits already applied to what it holds.
            redacted = BoundedAttributes(
                None, {key: value for key, value in cleaned.items() if value is not None}
            )
            redacted.dropped = attributes.dropped
            span._attributes = redacted  # pyright: ignore[reportPrivateUsage]
        if outbound:
            _strip_queries_from_error_text(span)


def _dropped(key: str, *, outbound: bool) -> bool:
    return (
        key in _DROPPED_ATTRIBUTES
        or key.startswith(_DROPPED_PREFIXES)
        or (outbound and key in _DROPPED_OUTBOUND_ATTRIBUTES)
    )


def _cleaned_url(url: str, *, outbound: bool) -> str | None:
    """`url` up to its query or fragment, or for an outbound call its scheme and host, else None.
    Not parsed: neither `?` nor `#` can stand unencoded before them, and a URL that does not
    parse must lose them too."""
    without_query = url.partition("?")[0].partition("#")[0]
    if not outbound:
        return without_query
    scheme, separator, rest = without_query.partition("://")
    host = rest.partition("/")[0].rpartition("@")[2]
    return f"{scheme}://{host}" if separator and host else None


def _strip_queries_from_error_text(span: Span) -> None:
    """An outbound call's error can quote its URL, as requests' `Max retries exceeded with url`
    does."""
    events = cast("BoundedList[Event]", span._events)  # pyright: ignore[reportPrivateUsage]
    if any(event.name == "exception" for event in events):
        # Unbounded: the span's event limit already applied to what it holds.
        stripped = cast("BoundedList[Event]", BoundedList(None))
        stripped.extend([_without_queries(event) for event in events])
        span._events = stripped  # pyright: ignore[reportPrivateUsage]
    description = span.status.description
    if description is not None:
        span._status = Status(  # pyright: ignore[reportPrivateUsage]
            span.status.status_code, _QUERY_IN_TEXT.sub("", description)
        )


def _without_queries(event: Event) -> Event:
    if event.name != "exception":
        return event
    attributes = {
        key: _QUERY_IN_TEXT.sub("", value)
        if key in ("exception.message", "exception.stacktrace") and isinstance(value, str)
        else value
        for key, value in (event.attributes or {}).items()
    }
    return Event(event.name, attributes, event.timestamp)


def _redacted(event: Event) -> Event:
    if event.name != "exception":
        return event
    attributes = {
        key: scrub_stacktrace(value)
        if key == "exception.stacktrace" and isinstance(value, str)
        else value
        for key, value in (event.attributes or {}).items()
        if key != "exception.message"
    }
    return Event(event.name, attributes, event.timestamp)


def _install_provider(
    settings: TracingSettings, *, service_name: str, service_version: str
) -> None:
    provider = TracerProvider(
        resource=Resource.create({"service.name": service_name, "service.version": service_version})
    )
    if settings.exporter is TraceExporter.CONSOLE:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    else:
        # The sizing of the Node services' instrumentation.ts.
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(endpoint=settings.traces_endpoint),
                max_queue_size=2048,
                max_export_batch_size=512,
                schedule_delay_millis=5000,
            )
        )
    trace.set_tracer_provider(provider)
    set_global_textmap(
        CompositePropagator([TraceContextTextMapPropagator(), W3CBaggagePropagator()])
    )
