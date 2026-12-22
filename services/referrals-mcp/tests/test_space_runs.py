"""How a research runs in its space's chat, whatever it asks: the chat, the polls, the delete,
and what a stopped or broken run gives back.
"""

import io
import json

from cryptography.fernet import Fernet
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind
import pytest

from tests.calls import error_text
from tests.calls import get_job
from tests.calls import network
from tests.calls import status
from tests.network_data import DONE_BLOCK
from tests.network_data import NAMED
from tests.network_data import PERSON
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.offline_server import NETWORK_SPACE_ID

TOOL = "research_network"
DONE = "2026-12-11T10:00:00.000Z"


def answer_text(narrative: str) -> str:
    """The skill's final message, with `narrative`."""
    return json.dumps({**DONE_BLOCK, "narrative": narrative})


async def test_returns_the_network_when_the_space_answers_within_the_call(
    client: McpClient,
) -> None:
    result = status(await client.call_tool(TOOL, NAMED))

    assert result.status == "done"
    assert result.kind == "research_network"
    assert network(result).narrative == "## Ada Example\nOne lead to ask first."


async def test_runs_the_request_in_a_hidden_chat_of_the_configured_space(
    client: McpClient, space: FakeSpace
) -> None:
    await client.call_tool(TOOL, NAMED)

    [chat] = space.bodies("/space/chat")
    assert chat == {
        "assistantId": NETWORK_SPACE_ID,
        "title": "Referral research",
        "source": "AGENT",
        "visible": False,
    }
    [message] = space.bodies("/space/message")
    assert message["assistantId"] == NETWORK_SPACE_ID
    assert message["chatId"] == "chat_1"
    assert message["autoApproveElicitation"] is True
    assert message["disableUserMemory"] is True


async def test_polls_the_whole_chat_without_the_model_requests(
    client: McpClient, space: FakeSpace
) -> None:
    await client.call_tool(TOOL, NAMED)

    [poll] = [request for request in space.requests if request.method == "GET"]
    assert poll.url.path == "/space/chat/chat_1/messages"
    assert dict(poll.url.params) == {"take": "1000", "skip": "0", "excludeGptRequest": "true"}


async def test_sends_the_configured_identity_and_no_service_id(
    client: McpClient, space: FakeSpace
) -> None:
    await client.call_tool(TOOL, NAMED)

    for request in space.requests:
        assert request.headers["x-company-id"] == "company_fake"
        assert request.headers["x-user-id"] == "user_fake"
        assert request.headers["x-api-version"] == "2026-03-01"
        assert "x-service-id" not in request.headers
        assert "authorization" not in request.headers


async def test_keeps_the_chat_once_the_answer_is_in(client: McpClient, space: FakeSpace) -> None:
    result = status(await client.call_tool(TOOL, NAMED))

    assert result.status == "done"
    assert [r.method for r in space.requests if r.method == "DELETE"] == []


async def test_deletes_a_failed_job_s_chat_on_a_second_try_when_the_first_fails(
    client: McpClient, space: FakeSpace
) -> None:
    space.poll_errors = [422]
    space.delete_errors = [422]

    result = await client.call_tool(TOOL, NAMED, raise_on_error=False)

    assert error_text(result) == "Unique could not run the request. Try again later."
    assert space.deleted == ["chat_1"]


async def test_fails_the_job_when_its_chat_cannot_be_deleted(
    client: McpClient, space: FakeSpace
) -> None:
    space.poll_errors = [422]
    space.delete_errors = [422, 422]

    result = await client.call_tool(TOOL, NAMED, raise_on_error=False)

    assert error_text(result) == "Unique could not run the request. Try again later."
    assert space.deleted == []
    assert [r.method for r in space.requests if r.method == "DELETE"] == ["DELETE", "DELETE"]


async def test_marks_the_call_with_the_job_kind_and_its_chat(
    client: McpClient, exporter: InMemorySpanExporter
) -> None:
    await client.call_tool(TOOL, NAMED)

    [call] = [
        span
        for span in exporter.get_finished_spans()
        if span.name == f"tools/call {TOOL}" and span.kind is SpanKind.SERVER
    ]
    assert call.attributes is not None
    assert call.attributes["job.kind"] == "research_network"
    assert call.attributes["job.chat_id"] == "chat_1"


async def test_returns_a_job_id_while_the_research_runs_and_the_result_later(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True

    running = status(await client.call_tool(TOOL, NAMED))
    space.hold = False
    done = await get_job(client, running.job_id)

    assert running.status == "running"
    assert running.network is None
    assert running.next_step.startswith(
        "The job is still running. If you have not called show_progress for this research yet, "
        "call it once now with tool `research_network`"
    )
    assert "Then call get_job with this job_id" in running.next_step
    assert done.status == "done"
    assert done.restarted is False
    assert len(space.bodies("/space/chat")) == 1


async def test_refuses_a_job_id_sealed_with_another_key(
    client: McpClient, space: FakeSpace
) -> None:
    forged = Fernet(Fernet.generate_key()).encrypt(b'{"chat_id": "chat_9"}').decode()

    result = await client.call_tool("get_job", {"job_id": forged}, raise_on_error=False)

    assert error_text(result) == (
        "This is not a job id this server gave, or it has expired. Make the request again."
    )
    assert space.requests == []


async def test_waits_for_the_last_answer_segment_and_any_segment_after_it(
    client: McpClient, space: FakeSpace
) -> None:
    space.segments = [
        {"segmentKind": "PROCESS", "text": "Planning", "completedAt": DONE},
        {"segmentKind": "ANSWER", "text": "Interim answer", "completedAt": DONE},
        {"segmentKind": "PROCESS", "text": "Searching again"},
    ]

    running = status(await client.call_tool(TOOL, NAMED))
    space.segments = [
        *space.segments[:2],
        {"segmentKind": "PROCESS", "text": "Searched again", "completedAt": DONE},
        {"segmentKind": "ANSWER", "text": answer_text("Final"), "completedAt": DONE},
    ]
    done = await get_job(client, running.job_id)

    assert running.status == "running"
    assert network(done).narrative == "Final"


@pytest.mark.parametrize(
    "segments",
    [
        pytest.param(
            [
                {"segmentKind": "ANSWER", "text": answer_text("Final"), "completedAt": DONE},
                {"segmentKind": "PROCESS", "text": "Wrap-up", "stoppedStreamingAt": DONE},
            ],
            id="a later segment that stopped streaming",
        ),
        pytest.param(
            [
                {"segmentKind": "PREFACE", "text": "Scheduled", "segmentIndex": -1},
                {"segmentKind": "ANSWER", "text": answer_text("Final"), "completedAt": DONE},
            ],
            id="a segment written ahead of the answer",
        ),
        pytest.param(
            [
                {"segmentKind": "ELICITATION", "text": "Approved", "completedAt": DONE},
                {"segmentKind": "ANSWER", "text": answer_text("Final"), "completedAt": DONE},
            ],
            id="an approval before the answer",
        ),
    ],
)
async def test_settles_a_turn_split_into_segments_on_its_last_answer(
    client: McpClient, space: FakeSpace, segments: list[dict[str, object]]
) -> None:
    space.segments = segments

    result = status(await client.call_tool(TOOL, NAMED))

    assert result.status == "done"
    assert network(result).narrative == "Final"


@pytest.mark.parametrize(
    "unanswered",
    [
        pytest.param(
            [
                {"segmentKind": "PROCESS", "text": "Searching", "stoppedStreamingAt": DONE},
                {"segmentKind": "ELICITATION", "text": "Approved", "completedAt": DONE},
            ],
            id="an approval",
        ),
        pytest.param(
            [{"segmentKind": "PROCESS", "text": "Searched", "completedAt": DONE}],
            id="a finished search step",
        ),
    ],
)
async def test_waits_for_an_answer_segment_however_the_turn_stands(
    client: McpClient, space: FakeSpace, unanswered: list[dict[str, object]]
) -> None:
    space.segments = unanswered

    running = status(await client.call_tool(TOOL, NAMED))
    space.segments = [
        *unanswered,
        {"segmentKind": "ANSWER", "text": answer_text("Final"), "completedAt": DONE},
    ]
    done = await get_job(client, running.job_id)

    assert running.status == "running"
    assert network(done).narrative == "Final"


async def test_keeps_polling_through_a_few_failed_polls(
    client: McpClient, space: FakeSpace
) -> None:
    space.poll_errors = [500, 500]

    result = status(await client.call_tool(TOOL, NAMED))

    assert result.status == "done"


RUNNING = {"completedAt": None}


@pytest.mark.parametrize(
    ("question", "answer", "message"),
    [
        pytest.param(
            {"userAbortedAt": DONE}, RUNNING, "stopped before it finished", id="turn aborted"
        ),
        pytest.param(
            {"turnInterruptionReason": "SYSTEM_INTERRUPTED"},
            RUNNING,
            "stopped before it finished",
            id="turn interrupted",
        ),
        pytest.param(
            {},
            {**RUNNING, "userAbortedAt": DONE, "stoppedStreamingAt": DONE},
            "stopped before it finished",
            id="answer aborted",
        ),
        pytest.param({}, {"text": "  "}, "finished without writing an answer", id="no text"),
    ],
)
async def test_reports_a_run_without_a_usable_answer_as_an_error(
    client: McpClient,
    space: FakeSpace,
    *,
    question: dict[str, object],
    answer: dict[str, object],
    message: str,
) -> None:
    """node-chat marks an aborted or interrupted turn on the question, not on the answer."""
    space.question = question
    space.answer = {**space.answer, **answer}

    result = await client.call_tool(TOOL, NAMED, raise_on_error=False)

    assert message in error_text(result)
    assert space.deleted == ["chat_1"]


async def test_reports_a_refusing_unique_without_its_address(
    client: McpClient, space: FakeSpace
) -> None:
    space.poll_errors = [422]

    result = await client.call_tool(TOOL, NAMED, raise_on_error=False)

    assert error_text(result) == "Unique could not run the request. Try again later."
    assert space.deleted == ["chat_1"]


async def test_leaves_the_run_alone_while_unique_fails_to_answer(
    client: McpClient, space: FakeSpace
) -> None:
    space.poll_errors = [503] * 1000

    running = status(await client.call_tool(TOOL, NAMED))
    space.poll_errors = []
    done = await get_job(client, running.job_id)

    assert running.status == "running"
    assert done.status == "done"
    assert space.deleted == []


async def test_reports_a_chat_unique_would_not_open_without_its_address(
    client: McpClient, space: FakeSpace, server_log: io.StringIO
) -> None:
    space.message_errors = [422]
    space.error_body = {"message": "Bad text about Ada Example"}

    result = await client.call_tool(TOOL, NAMED, raise_on_error=False)

    assert error_text(result) == "Unique could not run the request. Try again later."
    assert "Ada" not in server_log.getvalue()
    assert space.deleted == ["chat_1"]


async def test_keeps_the_person_out_of_the_logs_when_an_error_echoes_the_request(
    client: McpClient, space: FakeSpace, server_log: io.StringIO
) -> None:
    space.poll_errors = [422, 422, 422]
    space.error_body = {"message": "No answer about Ada Example of Exampleville"}

    result = await client.call_tool(TOOL, NAMED, raise_on_error=False)

    assert result.is_error
    lines = server_log.getvalue()
    assert "A poll of a space chat failed" in lines
    for value in PERSON.values():
        assert str(value) not in error_text(result)
        assert str(value) not in lines


async def test_fails_a_job_that_breaks_unexpectedly_and_deletes_its_chat(
    client: McpClient, space: FakeSpace
) -> None:
    space.segments = [
        {
            "segmentKind": "ANSWER",
            "text": answer_text("Final"),
            "completedAt": DONE,
            "createdAt": "garbled",
        }
    ]

    result = await client.call_tool(TOOL, NAMED, raise_on_error=False)

    assert error_text(result) == "The request failed unexpectedly."
    assert space.deleted == ["chat_1"]
