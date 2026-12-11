import json
import logging
from collections.abc import Iterator
from typing import cast

import pytest
from mcp_configs import ErrorDetailsPolicy
from mcp_configs import LoggingSettings
from mcp_configs import LogLevel
from mcp_configs import TraceExporter
from mcp_configs import TracingSettings
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from mcp_observability import SecretRedaction
from mcp_observability import configure_observability

_log = logging.getLogger("tests.defaults")


@pytest.fixture(autouse=True)
def root_handlers() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    levels = {name: logging.getLogger(name).level for name in ("tests", "mcp_observability")}
    root.handlers = []
    yield
    root.handlers, root.level = handlers, level
    for name, kept in levels.items():
        logging.getLogger(name).setLevel(kept)


def test_configure_observability_logs_at_the_level_and_with_the_redaction_given(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_observability(
        service_name="mcp-observability",
        own_loggers=("tests",),
        logging=LoggingSettings(log_level=LogLevel.WARNING),
        redaction=SecretRedaction(secrets=("kyckr-api-key-0123456789",)),
    )

    _log.info("hidden")
    _log.warning("Called with %s", "kyckr-api-key-0123456789")

    (line,) = [
        cast(dict[str, object], json.loads(line)) for line in capsys.readouterr().err.splitlines()
    ]
    assert line["msg"] == "Called with [Redacted]"


@pytest.mark.parametrize(("level", "disclosed"), [(LogLevel.INFO, False), (LogLevel.DEBUG, True)])
def test_a_span_keeps_the_disclosed_error_text_only_at_debug(
    monkeypatch: pytest.MonkeyPatch, level: LogLevel, disclosed: bool
) -> None:
    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)

    configure_observability(
        service_name="mcp-observability",
        own_loggers=("tests",),
        logging=LoggingSettings(log_level=level, error_details_policy=ErrorDetailsPolicy.DISCLOSE),
        tracing=TracingSettings(traces_exporter=TraceExporter.NONE),
    )
    with provider.get_tracer("tests").start_as_current_span("sell") as span:
        span.record_exception(KeyError("till-7 of a fictional shop"))

    (exported,) = exporter.get_finished_spans()
    assert ("till-7 of a fictional shop" in exported.to_json()) is disclosed
