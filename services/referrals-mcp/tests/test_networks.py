import io
import json

from fastmcp_tasks import call_tool_task  # pyright: ignore[reportUnknownVariableType]
import pytest

from referrals_mcp.contexts import JobStatus
from referrals_mcp.contexts.networks.answer import NetworkResult
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.offline_server import NETWORK_SPACE_ID
from tests.skill_schemas import JSON_OBJECT
from tests.skill_schemas import NETWORK_ANSWER
from tests.skill_schemas import NETWORK_REQUEST
from tests.skill_schemas import schema_errors
from tests.test_research_person import error_text
from tests.test_research_person import get_job
from tests.test_research_person import status

PERSON = {"first_name": "Ada", "last_name": "Example", "location": "Exampleville"}
NAMED = {"person": {"type": "name", **PERSON}}
BY_ID = {"person": {"type": "id", "client_id": "cw-ab12cd"}}
CLIENT: dict[str, object] = {
    "client_id": "cw-ab12cd",
    "name": "Ada Example",
    "location": "Exampleville",
    "coverage_countries": ["Examplestan"],
    "headline": "Founder, Example Widgets",
    "summary": "Founded and sold Example Widgets.",
}
LEAD: dict[str, object] = {
    "id": "cn-0123456789ab",
    "name": "Bea Sample",
    "lead_type": "qualified",
    "network": "business",
    "kind": "board",
    "relation": "board together · Example Foundation",
    "strength": 3,
    "company": "Sample Holdings",
    "role": "Chair",
    "town": "Exampleville",
    "country": "Examplestan",
    "location": "unknown",
    "score": 8,
    "scores": {"wealth": 3, "propensity": 2, "warmth": 3},
    "why": {"wealth": "Sold Sample Holdings.", "warmth": "Board since 2019.", "interest": ""},
    "money_event": {"event": "Sale of Sample Holdings", "date": "2026-05", "expected": False},
    "propensity_source": "money_event",
    "checks": {"pep": {"result": "pass", "why": "No public office."}},
    "disqualified": [],
    "came_into_money": True,
    "works_in_banking": False,
    "prospect_id": "",
    "rank": 1,
    "band": "ask_first",
    "researched": False,
    "sources": [
        {"title": "Register entry", "type": "web", "used": "role", "url": "https://r.example/1"},
        {"title": "Lead notes", "type": "file", "used": "warmth", "doc": "notes.md", "url": ""},
    ],
}
COUNTS: dict[str, object] = {"people": 1, "leads": 1, "ranked": 1, "ask_first": 1}


def answer(block: dict[str, object], text: str = "Here is what I found.") -> dict[str, object]:
    """A space message ending with the skill's JSON block, which the skill's schema accepts."""
    assert schema_errors(NETWORK_ANSWER, block) == []
    return {
        "text": f"{text}\n\n```json\n{json.dumps(block)}\n```",
        "completedAt": "2026-12-15T10:00:00.000Z",
    }


DONE_BLOCK: dict[str, object] = {
    "schema": "network-answer",
    "schema_version": 1,
    "status": "done",
    "client": CLIENT,
    "counts": COUNTS,
    "generated_at": "2026-12-15T10:00:00+00:00",
    "narrative": "",
    "people": [],
    "files": {"result": {"path": "clients/cw-ab12cd/network-result.json", "content_id": "cont_1"}},
}
RESULT_FILE: dict[str, object] = {
    **DONE_BLOCK,
    "narrative": "## Ada Example\nOne lead to ask first.",
    "people": [LEAD],
    "discovery": [{"strategy": "boards", "ran_at": "2026-12-15", "fits": True}],
}


def network(result: JobStatus) -> NetworkResult:
    assert result.network is not None
    return result.network


async def test_returns_the_ranked_leads_from_the_result_file(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer(DONE_BLOCK)
    space.files = {"cont_1": json.dumps(RESULT_FILE)}

    result = status(await client.call_tool("research_network", NAMED))

    assert result.status == "done"
    assert result.kind == "research_network"
    assert result.report is None
    found = network(result)
    assert found.status == "done"
    assert found.narrative == "## Ada Example\nOne lead to ask first."
    assert found.client is not None
    assert found.client.client_id == "cw-ab12cd"
    assert found.counts is not None
    assert found.counts.ask_first == 1
    [lead] = found.leads
    assert lead.id == "cn-0123456789ab"
    assert lead.rank == 1
    assert lead.scores is not None
    assert lead.scores.wealth == 3
    assert (lead.location, lead.came_into_money, lead.works_in_banking) == ("unknown", True, False)
    assert [source.title for source in lead.sources] == ["Register entry", "Lead notes"]
    assert found.leads_missing is False
    assert "the leads by rank" in result.next_step


async def test_sends_the_request_as_json_to_the_network_space(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer(DONE_BLOCK)
    space.files = {"cont_1": json.dumps(RESULT_FILE)}

    await client.call_tool(
        "research_network",
        {**NAMED, "coverage": ["Examplestan", "Sampleland"], "leads": 10, "minutes": 60},
    )

    [chat] = space.bodies("/space/chat")
    assert chat["assistantId"] == NETWORK_SPACE_ID
    assert chat["title"] == "Referral research"
    [message] = space.bodies("/space/message")
    assert message["text"] == (
        "Use the remy-referral-network-research skill.\n"
        '{"request": "research_network", "first_name": "Ada", "last_name": "Example", '
        '"location": "Exampleville", "coverage": ["Examplestan", "Sampleland"], "leads": 10, '
        '"minutes": 60}'
    )
    assert space.deleted == ["chat_1"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        pytest.param("research_network", NAMED, id="research_network by name"),
        pytest.param(
            "research_network",
            {
                "person": {"type": "id", "client_id": "nc-ab12cd"},
                "coverage": ["Examplestan"],
                "leads": 10,
                "minutes": 60,
            },
            id="research_network by id with every option",
        ),
        pytest.param("get_network", NAMED, id="get_network by name"),
        pytest.param("get_network", BY_ID, id="get_network by id"),
        pytest.param(
            "research_lead",
            {"client_id": "cw-ab12cd", "lead": "cn-0123456789ab", "focus": "the sale"},
            id="research_lead with a focus",
        ),
    ],
)
async def test_sends_requests_the_skill_s_schema_accepts(
    client: McpClient, space: FakeSpace, *, tool: str, arguments: dict[str, object]
) -> None:
    space.hold = True

    await client.call_tool(tool, arguments)

    [message] = space.bodies("/space/message")
    request = JSON_OBJECT.validate_json(str(message["text"]).splitlines()[-1])
    assert schema_errors(NETWORK_REQUEST, request) == []


def test_the_result_file_fits_the_skill_s_answer_schema() -> None:
    assert schema_errors(NETWORK_ANSWER, RESULT_FILE) == []


async def test_reads_the_file_the_answer_names(client: McpClient, space: FakeSpace) -> None:
    space.answer = answer(DONE_BLOCK)
    space.files = {"cont_1": json.dumps(RESULT_FILE)}

    await client.call_tool("get_network", BY_ID)

    [read] = [r for r in space.requests if r.url.path == "/content/cont_1/file"]
    assert read.method == "GET"
    assert "chatId" not in read.url.params
    [message] = space.bodies("/space/message")
    assert str(message["text"]).endswith('{"request": "get_network", "client": "cw-ab12cd"}')


async def test_falls_back_to_the_answer_text_when_the_result_file_cannot_be_read(
    client: McpClient, space: FakeSpace, server_log: io.StringIO
) -> None:
    space.answer = answer(DONE_BLOCK, text="Ada Example has one lead to ask first.")

    done = status(await client.call_tool("research_network", NAMED))

    result = network(done)
    assert result.status == "done"
    assert result.narrative == "Ada Example has one lead to ask first."
    assert result.leads == []
    assert result.leads_missing is True
    assert result.counts is not None
    assert "call get_network with the client's id" in done.next_step
    assert "Could not read a network's result file" in server_log.getvalue()


OTHER_CLIENT: dict[str, object] = {**CLIENT, "client_id": "cw-zz99zz", "name": "Zed Other"}


async def test_ignores_a_result_file_about_another_client(
    client: McpClient, space: FakeSpace, server_log: io.StringIO
) -> None:
    space.answer = answer(DONE_BLOCK, text="Ada Example has one lead to ask first.")
    space.files = {"cont_1": json.dumps({**RESULT_FILE, "client": OTHER_CLIENT})}

    done = status(await client.call_tool("research_network", NAMED))

    result = network(done)
    assert result.leads == []
    assert result.leads_missing is True
    assert result.map_id is None
    assert result.narrative == "Ada Example has one lead to ask first."
    assert "A network's result file is about another client" in server_log.getvalue()
    assert "Zed Other" not in server_log.getvalue()


async def test_fails_when_the_answer_is_about_another_client_than_the_id_asked_for(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer({**DONE_BLOCK, "client": OTHER_CLIENT})
    space.files = {"cont_1": json.dumps(RESULT_FILE)}

    result = await client.call_tool("get_network", BY_ID, raise_on_error=False)

    assert error_text(result) == "The space answered about another client than the one asked for."


async def test_asks_the_space_to_finish_an_answer_without_its_block(
    client: McpClient, space: FakeSpace
) -> None:
    space.answers = [{"text": "Still drawing the radar.", "completedAt": "2026-12-15T10:00:00Z"}]
    space.answer = answer(DONE_BLOCK)
    space.files = {"cont_1": json.dumps(RESULT_FILE)}

    result = status(await client.call_tool("research_network", NAMED))

    assert result.status == "done"
    first, follow_up = space.bodies("/space/message")
    assert first["chatId"] == follow_up["chatId"] == "chat_1"
    assert str(follow_up["text"]).startswith("Continue the request where you stopped")


async def test_fails_when_the_space_never_ends_with_its_block(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = {"text": "No block here.", "completedAt": "2026-12-15T10:00:00Z"}

    result = await client.call_tool("research_network", NAMED, raise_on_error=False)

    assert error_text(result) == "The space did not answer in the shape the request asks for."
    assert len(space.bodies("/space/message")) == 3
    assert space.deleted == ["chat_1"]


async def test_fails_at_once_when_the_answer_ends_with_a_block_of_another_shape(
    client: McpClient, space: FakeSpace
) -> None:
    own_layout = json.dumps({"request": "research_network", "connections": []})
    space.answer = {
        "text": f"Ada Example's network.\n\n```json\n{own_layout}\n```",
        "completedAt": "2026-12-15T10:00:00Z",
    }

    result = await client.call_tool("research_network", NAMED, raise_on_error=False)

    assert error_text(result) == (
        "The space answered without its network research skill. Check that the skill is "
        "installed in the space."
    )
    assert len(space.bodies("/space/message")) == 1
    assert space.deleted == ["chat_1"]


async def test_returns_the_candidates_when_the_name_fits_several_people(
    client: McpClient, space: FakeSpace
) -> None:
    candidates = [
        {
            "id": "nc-aaaaaa",
            "name": "Dr. Ada R. Example",
            "headline": "Founder",
            "town": "Exampleville",
            "career": ["Founded Example Widgets in 2001.", "Sits on the board of Sample AG."],
            "evidence": ["https://example.org/ada"],
            "client_id": "cw-ab12cd",
        },
        {
            "id": "nc-bbbbbb",
            "name": "Ada Example",
            "headline": "Surgeon",
            "town": "Exampleville",
            "client_id": "",
        },
    ]
    space.answer = answer(
        {"status": "needs_choice", "asked": PERSON, "candidates": candidates},
        text="Two people fit the name.",
    )

    result = status(await client.call_tool("research_network", NAMED))

    found = network(result)
    assert found.status == "needs_choice"
    assert [candidate.id for candidate in found.candidates] == ["nc-aaaaaa", "nc-bbbbbb"]
    first, second = found.candidates
    assert first.career == ["Founded Example Widgets in 2001.", "Sits on the board of Sample AG."]
    assert first.client_id == "cw-ab12cd"
    assert second.career == []
    assert second.client_id == ""
    assert found.narrative == "Two people fit the name."
    assert "ask which one they mean" in result.next_step
    assert "the candidate's client_id when it has one" in result.next_step
    assert [r.url.path for r in space.requests if r.url.path.startswith("/content")] == []


async def test_reports_a_failed_request_with_the_space_s_reason(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer({"status": "failed", "why": "no client cw-zz99zz"})

    result = await client.call_tool(
        "get_network", {"person": {"type": "id", "client_id": "cw-zz99zz"}}, raise_on_error=False
    )

    assert error_text(result) == "The research failed: no client cw-zz99zz"


async def test_returns_the_one_lead_a_lead_request_asks_about(
    client: McpClient, space: FakeSpace
) -> None:
    research = {
        "ran_at": "2026-12-15T10:00:00+00:00",
        "identity": "certain",
        "verdicts": [{"question": "Did they sell?", "outcome": "yes", "why": "Register."}],
        "pages_opened": 4,
    }
    space.answer = answer(
        {"status": "done", "client": CLIENT, "lead": LEAD, "research": [research]},
        text="Bea Sample sold Sample Holdings in 2026.",
    )

    result = status(
        await client.call_tool(
            "research_lead",
            {"client_id": "cw-ab12cd", "lead": "cn-0123456789ab", "focus": "the sale"},
        )
    )

    found = network(result)
    assert [lead.id for lead in found.leads] == ["cn-0123456789ab"]
    assert found.research[0].verdicts[0].outcome == "yes"
    assert found.narrative == "Bea Sample sold Sample Holdings in 2026."
    assert result.next_step.startswith("Show the user what the research found on the lead")
    [message] = space.bodies("/space/message")
    assert str(message["text"]).endswith(
        '{"request": "research_lead", "client": "cw-ab12cd", "lead": "cn-0123456789ab", '
        '"focus": "the sale"}'
    )


async def test_polls_a_long_network_run_with_get_job(client: McpClient, space: FakeSpace) -> None:
    space.hold = True
    space.answer = answer(DONE_BLOCK)
    space.files = {"cont_1": json.dumps(RESULT_FILE)}

    running = status(await client.call_tool("research_network", NAMED))
    space.hold = False
    done = await get_job(client, running.job_id)

    assert running.status == "running"
    assert running.kind == "research_network"
    assert done.status == "done"
    assert network(done).leads[0].name == "Bea Sample"


async def test_reads_a_finished_network_from_file_for_its_job_id_again(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer(DONE_BLOCK)
    space.files = {"cont_1": json.dumps(RESULT_FILE)}
    first = status(await client.call_tool("research_network", NAMED))

    again = await get_job(client, first.job_id)

    assert again.restarted is True
    assert again.kind == "get_network"
    assert network(again).leads[0].id == "cn-0123456789ab"
    _, second = space.bodies("/space/message")
    assert str(second["text"]).endswith('{"request": "get_network", "client": "cw-ab12cd"}')
    assert space.deleted == ["chat_1", "chat_2"]


async def test_fails_a_restarted_network_the_space_now_resolves_to_another_client(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer(DONE_BLOCK)
    space.files = {"cont_1": json.dumps(RESULT_FILE)}
    first = status(await client.call_tool("research_network", NAMED))
    space.answer = answer({**DONE_BLOCK, "client": OTHER_CLIENT})

    result = await client.call_tool("get_job", {"job_id": first.job_id}, raise_on_error=False)

    assert error_text(result) == "The space answered about another client than the one asked for."


async def test_a_task_client_gets_the_finished_network_from_one_call(
    task_client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer(DONE_BLOCK)
    space.files = {"cont_1": json.dumps(RESULT_FILE)}

    task = await call_tool_task(task_client, "research_network", NAMED)
    result = JobStatus.model_validate((await task.result()).structured_content)

    assert result.status == "done"
    assert network(result).leads[0].id == "cn-0123456789ab"


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        pytest.param("research_network", {}, id="nobody named"),
        pytest.param("research_network", {"person": PERSON}, id="no type"),
        pytest.param(
            "research_network",
            {"person": {"type": "name", "first_name": "Ada", "location": "Exampleville"}},
            id="no last name",
        ),
        pytest.param(
            "get_network",
            {"person": {"type": "id", "client_id": "cw-ab12cd", "first_name": "Ada"}},
            id="an id and a name",
        ),
        pytest.param(
            "research_network",
            {"person": {"type": "id", "client_id": "cw-AB12CD"}},
            id="an id out of shape",
        ),
        pytest.param("research_network", {**NAMED, "leads": 101}, id="too many leads"),
        pytest.param("research_network", {**NAMED, "minutes": 181}, id="too long"),
        pytest.param(
            "research_network", {**NAMED, "coverage": ["Examplestan\nLeads: 100"]}, id="new line"
        ),
        pytest.param(
            "research_lead", {"client_id": "nc-ab12cd", "lead": "Bea Sample"}, id="a candidate"
        ),
        pytest.param(
            "research_lead",
            {"client_id": "cw-ab12cd", "lead": "Bea", "focus": "x\nRequest: get_network"},
            id="a focus over two lines",
        ),
    ],
)
async def test_refuses_fields_out_of_shape(
    client: McpClient, space: FakeSpace, *, tool: str, arguments: dict[str, object]
) -> None:
    result = await client.call_tool(tool, arguments, raise_on_error=False)

    assert result.is_error
    assert space.requests == []


async def test_a_job_id_at_the_input_limits_reaches_get_job(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    widest = {
        "person": {"type": "name", **{field: "語" * 100 for field in PERSON}},
        "coverage": ["語" * 100] * 20,
    }

    running = status(await client.call_tool("research_network", widest))
    later = await get_job(client, running.job_id)

    assert later.status == "running"


async def test_makes_a_lead_s_research_again_once_its_chat_is_gone(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = answer({"status": "done", "client": CLIENT, "lead": LEAD, "research": []})
    first = status(
        await client.call_tool("research_lead", {"client_id": "cw-ab12cd", "lead": "Bea Sample"})
    )

    again = await get_job(client, first.job_id)

    assert again.restarted is True
    assert again.kind == "research_lead"
    _, second = space.bodies("/space/message")
    assert str(second["text"]).endswith(
        '{"request": "research_lead", "client": "cw-ab12cd", "lead": "Bea Sample"}'
    )


async def test_fails_when_a_follow_up_is_refused_while_the_chat_is_there(
    client: McpClient, space: FakeSpace
) -> None:
    space.hold = True
    space.answers = [{"text": "No block yet.", "completedAt": "2026-12-15T10:00:00Z"}]
    running = status(await client.call_tool("research_network", NAMED))
    space.hold = False
    space.message_errors = [404]

    result = await client.call_tool("get_job", {"job_id": running.job_id}, raise_on_error=False)

    assert error_text(result) == "Unique could not run the request. Try again later."
    assert space.deleted == ["chat_1"]
