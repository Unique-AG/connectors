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
from tests.calls import NO_RESULT
from tests.network_data import DONE_BLOCK
from tests.network_data import OTHER_CLIENT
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
    elif case == "refused to poll":
        space.poll_errors = [422, 422, 422]
        space.error_body = {"message": f"{ERROR_BODY} Zebediah"}
    elif case == "answered in another shape":
        space.answer = {"text": [f"{NARRATIVE} Zebediah"], "completedAt": DONE}
    elif case == "answered without the skill":
        block = json.dumps({"connections": [f"{NARRATIVE} Zebediah"]})
        space.answer = {"text": f"```json\n{block}\n```", "completedAt": DONE}
    elif case == "answered without a block":
        space.answer = {"text": f"{NARRATIVE} Zebediah", "completedAt": DONE}
    elif case == "answered about another person":
        space.answer = {
            "text": json.dumps({**DONE_BLOCK, "client": OTHER_CLIENT, "narrative": NARRATIVE}),
            "completedAt": DONE,
        }
    elif case == "answered with nothing":
        space.answer = {"text": " ", "completedAt": DONE}
    elif case == "stopped early":
        space.question = {"userAbortedAt": DONE}
        space.answer = {"text": f"{NARRATIVE} Zebediah", "completedAt": None}
    elif case == "broke unexpectedly":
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
        "refused to poll",
        "answered in another shape",
        "broke unexpectedly",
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


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("failed in the space", "failed in the space"),
        ("answered without the skill", "answered without the skill"),
        ("answered without a block", "answer without a result"),
        ("answered about another person", "answer about another person"),
        ("answered with nothing", "empty answer"),
        ("stopped early", "stopped early"),
        ("refused to poll", "unique error"),
        ("answered in another shape", "unique error"),
        ("broke unexpectedly", "unexpected error"),
    ],
)
async def test_logs_why_a_research_has_no_result_and_nothing_about_the_person(
    upstream_settings: UpstreamSettings, *, server_log: io.StringIO, case: str, reason: str
) -> None:
    space = failing_space(case)
    arguments: dict[str, JsonValue] = ARGUMENTS
    async with PollingClient(build_server(upstream_settings, space.transport())) as client:
        if case == "answered about another person":
            # Only a request by id says which person the answer must be about.
            wrong, space.answer = space.answer, FakeSpace().answer
            _ = await client.call_tool("research_network", ARGUMENTS)
            space.answer = wrong
            arguments = {"person": {"type": "id", "client_id": "cw-ab12cd"}}
        result = await client.call_tool("research_network", arguments, raise_on_error=False)

    lines = server_log.getvalue()
    [ended] = [
        line
        for line in map(JSON_OBJECT.validate_json, lines.splitlines())
        if line["msg"] == "A research ended without a result"
    ]
    assert error_text(result) == NO_RESULT
    assert ended["reason"] == reason
    assert [value for value in PRIVATE if value in lines] == []
