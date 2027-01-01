"""No log line or span names the person researched, the place, the prompt or the answer, however
a research ends; every value below comes only from the caller or the space.
"""

import asyncio
from collections.abc import Iterator
import io
import json

from fastmcp import Client
from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]
from mcp_configs import ErrorDetailsPolicy
from mcp_configs import TraceExporter
from mcp_configs import TracingSettings
from mcp_observability import configure_tracing
from opentelemetry import trace
from opentelemetry.instrumentation.httpx import HTTPX2ClientInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import JsonValue
import pytest

from referrals_mcp.upstream import UpstreamSettings
from tests.calls import error_text
from tests.calls import MAY_WORK
from tests.calls import WILL_FAIL
from tests.network_data import DONE_BLOCK
from tests.news_data import NEWS_BLOCK
from tests.offline_server import build_server
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.offline_server import PollingClient
from tests.skill_schemas import JSON_OBJECT

PERSON: dict[str, JsonValue] = {
    "type": "name",
    "first_name": "Zebediah",
    "last_name": "Quixotesque",
    "location": "Timbuktuville",
}
ARGUMENTS: dict[str, JsonValue] = {"person": PERSON}
LEAD = "Linnetcanary"
FOCUS = "Fieldfarecanary"
WHY = "Whinchatcanary"
ERROR_BODY = "Errbodycanary"
NARRATIVE = "Nightingalecanary"
PRIVATE = [
    "Zebediah",
    "Quixotesque",
    "Timbuktuville",
    LEAD,
    FOCUS,
    WHY,
    ERROR_BODY,
    NARRATIVE,
]
DONE = "2026-12-11T10:00:00.000Z"


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    """The spans of one test, redacted as production redacts them, outbound calls included."""
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    _ = configure_tracing(
        TracingSettings(traces_exporter=TraceExporter.NONE),
        service_name="referrals-mcp",
        service_version="0",
        error_details_policy=ErrorDetailsPolicy.REDACT,
    )
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    instrumentor = HTTPX2ClientInstrumentor()
    instrumentor.instrument()
    yield exporter
    instrumentor.uninstrument()
    exporter.shutdown()


def failing_space(case: str) -> FakeSpace:
    space = FakeSpace()
    if case == "done":
        block = {**DONE_BLOCK, "narrative": f"{NARRATIVE} on Zebediah Quixotesque"}
        space.answer = {"text": json.dumps(block), "completedAt": DONE}
    elif case == "failed in the space":
        space.answer = {
            "text": json.dumps({"status": "failed", "why": f"{WHY} Zebediah"}),
            "completedAt": DONE,
        }
    elif case == "refused to open":
        space.message_errors = [422]
        space.error_body = {"message": f"{ERROR_BODY} Zebediah"}
    elif case == "error from Unique":
        space.poll_errors = [422, 422, 422]
        space.error_body = {"message": f"{ERROR_BODY} Zebediah"}
    elif case == "answered in another shape":
        space.answer = {"text": [f"{NARRATIVE} Zebediah"], "completedAt": DONE}
    elif case == "answered without the skill":
        block = json.dumps({"connections": [f"{NARRATIVE} Zebediah"]})
        space.answer = {"text": f"```json\n{block}\n```", "completedAt": DONE}
    elif case == "answer without a result":
        space.answer = {"text": f"{NARRATIVE} Zebediah", "completedAt": DONE}
    elif case == "empty answer":
        space.answer = {"text": " ", "completedAt": DONE}
    elif case == "stopped early":
        space.question = {"userAbortedAt": DONE}
        space.answer = {"text": f"{NARRATIVE} Zebediah", "completedAt": None}
    elif case == "unexpected error":
        space.segments = [
            {
                "segmentKind": "ANSWER",
                "text": json.dumps({**DONE_BLOCK, "narrative": NARRATIVE}),
                "completedAt": DONE,
                "createdAt": "Zebediah",
            }
        ]
    return space


def network_id_of(result: object) -> str | None:
    match result:
        case {"network": {"network_id": str() as network_id}}:
            return network_id
        case _:
            return None


async def research_by_polling(client: PollingClient) -> None:
    result = await client.call_tool("research_network", ARGUMENTS, raise_on_error=False)
    _ = await client.call_tool(
        "show_progress",
        {"tool": "research_network", "arguments": ARGUMENTS},
        raise_on_error=False,
    )
    network_id = network_id_of(result.structured_content)
    if network_id is not None:
        _ = await client.call_tool("get_network_people", {"network_id": network_id})
        _ = await client.call_tool("get_research_records", {"network_id": network_id})
        _ = await client.call_tool(
            "research_lead",
            {"network_id": network_id, "lead": LEAD},
            raise_on_error=False,
        )
        # Words beside the name are refused, and logged no more than an answer is.
        _ = await client.call_tool(
            "research_lead",
            {"network_id": network_id, "lead": LEAD, "focus": FOCUS},
            raise_on_error=False,
        )


async def research_as_a_task(client: McpClient) -> None:
    task = await call_tool_task(client, "research_network", ARGUMENTS, raise_on_error=False)
    async with asyncio.timeout(10):
        result = await task.result()
    network_id = network_id_of(result.structured_content)
    if network_id is not None:
        lead = await call_tool_task(
            client,
            "research_lead",
            {"network_id": network_id, "lead": LEAD},
            raise_on_error=False,
        )
        async with asyncio.timeout(10):
            _ = await lead.result()


@pytest.mark.parametrize(
    "case",
    [
        "done",
        "failed in the space",
        "refused to open",
        "error from Unique",
        "answered in another shape",
        "unexpected error",
    ],
)
@pytest.mark.parametrize("as_task", [False, True], ids=["polling", "task"])
async def test_writes_no_person_prompt_or_answer_to_logs_or_spans(
    upstream_settings: UpstreamSettings,
    *,
    server_log: io.StringIO,
    spans: InMemorySpanExporter,
    case: str,
    as_task: bool,
) -> None:
    space = failing_space(case)
    server = build_server(upstream_settings, space.transport())

    if as_task:
        async with Client(server) as client:
            await research_as_a_task(client)
    else:
        async with PollingClient(server) as client:
            await research_by_polling(client)

    lines = server_log.getvalue()
    traced = "\n".join(span.to_json() for span in spans.get_finished_spans())
    assert space.requests, "the research reached the space"
    assert lines, "the server logged the research"
    assert traced, "the server traced the research"
    assert [value for value in PRIVATE if value in lines] == []
    assert [value for value in PRIVATE if value in traced] == []


@pytest.mark.parametrize("status", ["done", "failed"])
@pytest.mark.parametrize("as_task", [False, True], ids=["polling", "task"])
async def test_writes_nothing_of_a_request_for_news_to_logs_or_spans(
    upstream_settings: UpstreamSettings,
    *,
    server_log: io.StringIO,
    spans: InMemorySpanExporter,
    status: str,
    as_task: bool,
) -> None:
    space = failing_space("failed in the space")
    if status == "done":
        block = {**NEWS_BLOCK, "narrative": f"{NARRATIVE} on Zebediah Quixotesque"}
        space.answer = {"text": json.dumps(block), "completedAt": DONE}
    server = build_server(upstream_settings, space.transport())
    arguments = {**ARGUMENTS, "since": "2026-10-01"}

    async with (Client if as_task else PollingClient)(server) as client:
        if as_task:
            task = await call_tool_task(client, "research_news", arguments, raise_on_error=False)
            result = await task.result()
        else:
            result = await client.call_tool("research_news", arguments, raise_on_error=False)

    lines = server_log.getvalue()
    traced = "\n".join(span.to_json() for span in spans.get_finished_spans())
    assert result.is_error is (status == "failed")
    assert lines, "the server logged the research"
    assert traced, "the server traced the research"
    assert [value for value in PRIVATE if value in lines] == []
    assert [value for value in PRIVATE if value in traced] == []


@pytest.mark.parametrize(
    ("reason", "error"),
    [
        ("failed in the space", WILL_FAIL),
        ("answered without the skill", WILL_FAIL),
        ("answer without a result", MAY_WORK),
        ("empty answer", MAY_WORK),
        ("stopped early", MAY_WORK),
        ("error from Unique", WILL_FAIL),
        ("unexpected error", WILL_FAIL),
    ],
)
async def test_logs_why_a_research_failed_and_nothing_about_the_person(
    upstream_settings: UpstreamSettings, *, server_log: io.StringIO, reason: str, error: str
) -> None:
    server = build_server(upstream_settings, failing_space(reason).transport())

    async with PollingClient(server) as client:
        result = await client.call_tool("research_network", ARGUMENTS, raise_on_error=False)

    lines = server_log.getvalue()
    assert error_text(result) == error
    assert [
        line["reason"]
        for line in map(JSON_OBJECT.validate_json, lines.splitlines())
        if line["msg"] == "A research ended without a result"
    ] == [reason]
    assert [value for value in PRIVATE if value in lines] == []
