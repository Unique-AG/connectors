import json

from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]
import pytest

from referrals_mcp.contexts import JobStatus
from tests.calls import error_text
from tests.calls import get_job
from tests.calls import network
from tests.calls import news
from tests.calls import status
from tests.calls import WILL_FAIL
from tests.network_data import answer
from tests.network_data import CHOICE_BLOCK
from tests.network_data import DONE_BLOCK
from tests.network_data import NAMED
from tests.network_data import PERSON
from tests.news_data import NEWS
from tests.news_data import news_answer
from tests.news_data import NEWS_BLOCK
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.offline_server import NETWORK_SPACE_ID
from tests.skill_schemas import JSON_OBJECT
from tests.skill_schemas import NEWS_REQUEST
from tests.skill_schemas import schema_errors


def by_id(client_id: str) -> dict[str, object]:
    return {"person": {"type": "id", "client_id": client_id}}


async def test_returns_the_news_with_the_person_they_are_about(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = news_answer()

    result = status(await client.call_tool("research_news", NAMED))

    assert result.status == "done"
    assert result.kind == "research_news"
    assert result.network is None
    found = news(result)
    assert found.status == "done"
    assert found.narrative == NEWS
    assert found.since == "2026-10-01"
    assert found.generated_at == "2026-12-15T10:00:00+01:00"
    assert found.candidates == []
    assert found.person is not None
    assert found.person.model_dump() == NEWS_BLOCK["person"]
    assert "the links to its pages" in result.next_step
    assert "show_network" not in result.next_step


async def test_leaves_out_the_marks_unique_numbers_the_links_with(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = news_answer(narrative=NEWS.replace("widgets)", "widgets) <sup>1</sup>"))

    found = news(status(await client.call_tool("research_news", NAMED)))

    assert "<sup>" not in found.narrative
    assert "([Example Times](https://times.example/widgets)" in found.narrative


async def test_sends_the_request_as_json_to_the_network_space(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = news_answer()

    _ = await client.call_tool("research_news", {**NAMED, "since": "2026-10-01", "minutes": 5})

    [chat] = space.bodies("/space/chat")
    assert chat["assistantId"] == NETWORK_SPACE_ID
    assert chat["title"] == "News research"
    [message] = space.bodies("/space/message")
    assert message["text"] == (
        "Use the remy-referral-network-research skill.\n"
        '{"request": "research_news", "first_name": "Ada", "last_name": "Example", '
        '"location": "Exampleville", "since": "2026-10-01", "minutes": 5}'
    )


@pytest.mark.parametrize(
    "arguments",
    [NAMED, {**by_id("nc-ab12cd"), "since": "2026-10-01", "minutes": 5}],
    ids=["by name", "by id with every option"],
)
async def test_sends_requests_the_skill_s_schema_accepts(
    client: McpClient, space: FakeSpace, arguments: dict[str, object]
) -> None:
    # The id comes from an earlier answer.
    space.answer = news_answer()
    _ = await client.call_tool("research_news", NAMED)

    _ = await client.call_tool("research_news", arguments)

    message = space.bodies("/space/message")[-1]
    request = JSON_OBJECT.validate_json(str(message["text"]).splitlines()[-1])
    assert schema_errors(NEWS_REQUEST, request) == []


@pytest.mark.parametrize(
    "arguments",
    [
        {**NAMED, "since": "last October"},
        {**NAMED, "since": "2999-01-01"},
        {**NAMED, "minutes": 0},
        {**NAMED, "minutes": 61},
        {**NAMED, "leads": 5},
    ],
    ids=["no day", "a day ahead", "no time", "too much time", "a network's field"],
)
async def test_refuses_fields_out_of_shape_before_it_opens_a_chat(
    client: McpClient, space: FakeSpace, arguments: dict[str, object]
) -> None:
    result = await client.call_tool("research_news", arguments, raise_on_error=False)

    assert result.is_error
    assert space.requests == []


async def test_asks_which_person_is_meant_when_the_name_fits_several(
    client: McpClient, space: FakeSpace
) -> None:
    space.answers = [answer(CHOICE_BLOCK), news_answer()]

    result = status(await client.call_tool("research_news", NAMED))
    chosen = await client.call_tool("research_news", by_id("nc-ab12cd"))

    found = news(result)
    assert found.status == "needs_choice"
    assert [candidate.id for candidate in found.candidates] == ["nc-ab12cd", "nc-cd34ef"]
    assert found.person is None
    assert "call research_news again" in result.next_step
    assert news(status(chosen)).status == "done"


async def test_says_when_nobody_fits_the_name(client: McpClient, space: FakeSpace) -> None:
    space.answer = answer({"status": "not_found", "asked": PERSON})

    result = status(await client.call_tool("research_news", NAMED))

    assert news(result).status == "not_found"
    assert result.next_step.startswith("Nobody matching the name and place was found.")


async def test_a_person_the_news_named_can_be_researched_by_id_with_the_other_tool(
    client: McpClient, space: FakeSpace
) -> None:
    space.answers = [news_answer(), answer(DONE_BLOCK), news_answer()]

    _ = await client.call_tool("research_news", NAMED)
    found = network(status(await client.call_tool("research_network", by_id("nc-ab12cd"))))
    later = news(status(await client.call_tool("research_news", by_id("cw-ab12cd"))))

    assert found.client is not None
    assert found.client.client_id == "cw-ab12cd"
    assert later.status == "done"


@pytest.mark.parametrize(
    "block",
    [
        {"schema": "network-answer", "status": "failed", "why": "no person nc-ab12cd"},
        DONE_BLOCK,
        {**NEWS_BLOCK, "person": {"id": "nc-zz99zz", "name": "Zed Other"}},
        {**NEWS_BLOCK, "person": {"id": "cw-zz99zz", "name": "Zed Other"}},
        {**NEWS_BLOCK, "narrative": ""},
    ],
    ids=[
        "failed in the space",
        "a network",
        "about another person",
        "about another client",
        "without a text",
    ],
)
async def test_fails_when_the_space_answers_without_the_news_asked_for(
    client: McpClient, space: FakeSpace, block: dict[str, object]
) -> None:
    space.answers = [
        news_answer(),
        {"text": json.dumps(block), "completedAt": "2026-12-15T10:00:00.000Z"},
    ]
    _ = await client.call_tool("research_news", NAMED)

    result = await client.call_tool("research_news", by_id("nc-ab12cd"), raise_on_error=False)

    assert error_text(result) == WILL_FAIL
    assert space.deleted == ["chat_2"]


async def test_says_a_new_research_of_the_news_takes_minutes(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = {"text": " ", "completedAt": "2026-12-15T10:00:00.000Z"}

    result = await client.call_tool("research_news", NAMED, raise_on_error=False)

    assert error_text(result).endswith("A new research may work, and takes a few minutes.")


async def test_polls_a_long_run_with_get_job(client: McpClient, space: FakeSpace) -> None:
    space.answer = news_answer()
    space.hold = True

    running = status(await client.call_tool("research_news", {**NAMED, "since": "2026-10-01"}))
    space.hold = False
    done = await get_job(client, running.job_id)
    again = await get_job(client, running.job_id)

    assert running.status == "running"
    assert running.progress is not None
    assert running.progress.startswith("Researching the news")
    assert news(done).narrative == NEWS
    assert news(again) == news(done)


async def test_a_task_client_gets_the_finished_news_from_one_call(
    task_client: McpClient, space: FakeSpace
) -> None:
    space.answer = news_answer()

    task = await call_tool_task(task_client, "research_news", NAMED)
    result = JobStatus.model_validate((await task.result()).structured_content)

    assert news(result).narrative == NEWS
