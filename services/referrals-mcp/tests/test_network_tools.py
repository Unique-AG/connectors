"""The tools that read a finished network by its id, and the view that shows it."""

from collections.abc import Sequence
import io
import json

from mcp_types import TextContent
from mcp_types import TextResourceContents
from pydantic import JsonValue
import pytest

from referrals_mcp.contexts import Lead
from referrals_mcp.contexts import NetworkPeople
from referrals_mcp.contexts import ResearchRecords
from tests.calls import error_text
from tests.calls import get_job
from tests.calls import network
from tests.calls import status
from tests.network_data import answer
from tests.network_data import LEAD_BLOCK
from tests.network_data import NAMED
from tests.network_data import network_id
from tests.network_data import OTHER_CLIENT
from tests.network_data import RECORDS
from tests.network_data import RESULT_FILE
from tests.offline_server import FakeSpace
from tests.offline_server import HANDLE_KEY
from tests.offline_server import McpClient

VIEW_URI = "ui://referrals/research.html"
UNKNOWN = (
    "This is not a network_id this server gave, or it has expired. Run research_network for "
    "the person again to get a new one."
)
UNREADABLE = "The network could not be read. Try again later."
REPLACED = (
    "A later research of this person drew this network again, so this network_id no longer "
    "opens it. Use the network_id of the latest research."
)
# The result file as a later research of the same person drew it again under the same id.
REDRAWN = json.dumps({**RESULT_FILE, "generated_at": "2026-12-16T09:00:00+00:00"})
# A lead's research that answered just after it drew the file as REDRAWN.
LEAD_ANSWER = answer(LEAD_BLOCK) | {"completedAt": "2026-12-16T09:05:00.000Z"}
# The file as a research of the person drew it again a day after the lead's.
LATER = json.dumps({**RESULT_FILE, "generated_at": "2026-12-17T08:00:00+00:00"})


def text_of(content: Sequence[object]) -> str:
    (block,) = content
    assert isinstance(block, TextContent)
    return block.text


async def test_gives_everyone_in_the_network_once_without_their_sources(
    client: McpClient, space: FakeSpace
) -> None:
    result = await client.call_tool("get_network_people", {"network_id": network_id(HANDLE_KEY)})

    assert result.structured_content is None
    people = NetworkPeople.model_validate_json(text_of(result.content))
    assert [person.id for person in people.people] == ["cn-0123456789ab", "cn-ba98765432dc"]
    assert people.total == 2
    assert people.next_offset is None
    assert people.client is not None
    assert people.client.client_id == "cw-ab12cd"
    assert people.generated_at == "2026-12-15T10:00:00+00:00"
    assert "Register entry" not in text_of(result.content)
    [read] = [r for r in space.requests if r.url.path == "/content/cont_1/file"]
    assert read.method == "GET"


@pytest.mark.parametrize(
    ("page", "ids", "next_offset"),
    [
        ({"limit": 1}, ["cn-0123456789ab"], 1),
        ({"offset": 1, "limit": 1}, ["cn-ba98765432dc"], None),
        ({"offset": 5}, [], None),
    ],
    ids=["first", "last", "past_the_end"],
)
async def test_gives_the_people_a_page_at_a_time(
    client: McpClient, page: dict[str, int], *, ids: list[str], next_offset: int | None
) -> None:
    result = await client.call_tool(
        "get_network_people", {"network_id": network_id(HANDLE_KEY), **page}
    )

    people = NetworkPeople.model_validate_json(text_of(result.content))
    assert [person.id for person in people.people] == ids
    assert people.total == 2
    assert people.next_offset == next_offset


@pytest.mark.parametrize(
    "page", [{"limit": 0}, {"limit": 101}, {"offset": -1}], ids=["none", "too_many", "negative"]
)
async def test_refuses_a_page_out_of_bounds(client: McpClient, page: dict[str, int]) -> None:
    result = await client.call_tool(
        "get_network_people",
        {"network_id": network_id(HANDLE_KEY), **page},
        raise_on_error=False,
    )

    assert result.is_error


async def test_gives_the_research_records_as_the_space_wrote_them(client: McpClient) -> None:
    result = await client.call_tool("get_research_records", {"network_id": network_id(HANDLE_KEY)})

    assert result.structured_content is None
    records = ResearchRecords.model_validate_json(text_of(result.content))
    assert records.records == RECORDS
    assert records.total == 3
    assert records.next_offset is None


@pytest.mark.parametrize(
    ("page", "expected", "next_offset"),
    [
        ({"limit": 2}, RECORDS[:2], 2),
        ({"offset": 2, "limit": 2}, RECORDS[2:], None),
        ({"offset": 5}, [], None),
    ],
    ids=["first", "last", "past_the_end"],
)
async def test_gives_the_research_records_a_page_at_a_time(
    client: McpClient,
    page: dict[str, int],
    *,
    expected: list[JsonValue],
    next_offset: int | None,
) -> None:
    result = await client.call_tool(
        "get_research_records", {"network_id": network_id(HANDLE_KEY), **page}
    )

    records = ResearchRecords.model_validate_json(text_of(result.content))
    assert records.records == expected
    assert records.next_offset == next_offset


async def test_says_when_a_network_was_researched_before_the_space_kept_its_records(
    client: McpClient, space: FakeSpace
) -> None:
    space.files = {"cont_1": json.dumps({**RESULT_FILE, "records": []})}

    result = await client.call_tool(
        "get_research_records", {"network_id": network_id(HANDLE_KEY)}, raise_on_error=False
    )

    assert error_text(result).startswith("The research records could not be read: the network was")


async def test_gives_one_lead_with_their_sources(client: McpClient) -> None:
    result = await client.call_tool(
        "get_lead_details",
        {"network_id": network_id(HANDLE_KEY), "lead_id": "cn-0123456789ab"},
    )

    lead = Lead.model_validate(result.structured_content)
    assert lead.name == "Bea Sample"
    assert [source.title for source in lead.sources] == ["Register entry", "Lead notes"]
    assert lead.checks["pep"].why == "No public office."


async def test_names_no_file_of_the_run_user_s_knowledge_base_in_a_lead_s_sources(
    client: McpClient,
) -> None:
    result = await client.call_tool(
        "get_lead_details",
        {"network_id": network_id(HANDLE_KEY), "lead_id": "cn-0123456789ab"},
    )

    assert "notes.md" not in json.dumps(result.structured_content)


async def test_says_when_the_network_has_no_such_lead(client: McpClient) -> None:
    result = await client.call_tool(
        "get_lead_details",
        {"network_id": network_id(HANDLE_KEY), "lead_id": "cn-ffffffffffff"},
        raise_on_error=False,
    )

    assert error_text(result).startswith("The lead could not be read: the network has no lead")


@pytest.mark.parametrize(
    ("tool", "extra"),
    [
        pytest.param("get_network_people", {}, id="get_network_people"),
        pytest.param("get_research_records", {}, id="get_research_records"),
        pytest.param("get_lead_details", {"lead_id": "cn-0123456789ab"}, id="get_lead_details"),
    ],
)
async def test_refuses_a_file_about_another_client(
    client: McpClient,
    space: FakeSpace,
    server_log: io.StringIO,
    *,
    tool: str,
    extra: dict[str, object],
) -> None:
    space.files = {"cont_1": json.dumps({**RESULT_FILE, "client": OTHER_CLIENT})}

    result = await client.call_tool(
        tool, {"network_id": network_id(HANDLE_KEY), **extra}, raise_on_error=False
    )

    assert result.is_error
    assert "A network's result file is about another client" in server_log.getvalue()
    assert "Zed Other" not in server_log.getvalue()


@pytest.mark.parametrize(
    ("tool", "extra"),
    [
        pytest.param("get_network_people", {}, id="get_network_people"),
        pytest.param("get_research_records", {}, id="get_research_records"),
        pytest.param("get_lead_details", {"lead_id": "cn-0123456789ab"}, id="get_lead_details"),
    ],
)
async def test_refuses_a_network_a_later_research_drew_again(
    client: McpClient, space: FakeSpace, *, tool: str, extra: dict[str, object]
) -> None:
    earlier = network(status(await client.call_tool("research_network", NAMED)))
    assert earlier.network_id is not None
    space.files = {"cont_1": REDRAWN}

    result = await client.call_tool(
        tool, {"network_id": earlier.network_id, **extra}, raise_on_error=False
    )

    assert error_text(result) == REPLACED


async def test_reads_the_file_through_a_network_id_that_holds_no_drawing_time(
    client: McpClient, space: FakeSpace
) -> None:
    space.files = {"cont_1": REDRAWN}

    result = await client.call_tool("get_network_people", {"network_id": network_id(HANDLE_KEY)})

    assert NetworkPeople.model_validate_json(text_of(result.content)).total == 2


async def test_opens_the_network_a_lead_s_research_drew_again_and_not_the_earlier_one(
    client: McpClient, space: FakeSpace
) -> None:
    earlier = network(status(await client.call_tool("research_network", NAMED)))
    assert earlier.network_id is not None
    space.answer = LEAD_ANSWER
    space.files = {"cont_1": REDRAWN}

    lead = network(
        status(
            await client.call_tool(
                "research_lead", {"network_id": earlier.network_id, "lead": "cn-0123456789ab"}
            )
        )
    )
    assert lead.network_id is not None
    people = await client.call_tool("get_network_people", {"network_id": lead.network_id})
    replaced = await client.call_tool(
        "get_network_people", {"network_id": earlier.network_id}, raise_on_error=False
    )

    assert NetworkPeople.model_validate_json(text_of(people.content)).total == 2
    assert error_text(replaced) == REPLACED


async def test_refuses_a_lead_s_network_once_a_later_research_drew_its_file_again(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = LEAD_ANSWER
    space.files = {"cont_1": REDRAWN}
    lead = network(
        status(
            await client.call_tool(
                "research_lead", {"network_id": network_id(HANDLE_KEY), "lead": "cn-0123456789ab"}
            )
        )
    )
    assert lead.network_id is not None
    space.files = {"cont_1": LATER}

    result = await client.call_tool(
        "get_network_people", {"network_id": lead.network_id}, raise_on_error=False
    )

    assert error_text(result) == REPLACED


async def test_keeps_a_lead_s_network_on_its_drawing_when_read_again_after_a_later_one(
    client: McpClient, space: FakeSpace
) -> None:
    earlier = network(status(await client.call_tool("research_network", NAMED)))
    assert earlier.network_id is not None
    space.answer = LEAD_ANSWER
    space.files = {"cont_1": REDRAWN}
    first = status(
        await client.call_tool(
            "research_lead", {"network_id": earlier.network_id, "lead": "cn-0123456789ab"}
        )
    )
    space.files = {"cont_1": LATER}

    # Read again from its chat, after a later research of the person drew the file again.
    again = network(await get_job(client, first.job_id))
    assert again.network_id is not None
    replaced = await client.call_tool(
        "get_network_people", {"network_id": again.network_id}, raise_on_error=False
    )

    assert error_text(replaced) == REPLACED


async def test_keeps_a_lead_s_network_on_its_drawing_after_a_redraw_soon_after_its_answer(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = LEAD_ANSWER
    space.files = {"cont_1": REDRAWN}
    first = status(
        await client.call_tool(
            "research_lead", {"network_id": network_id(HANDLE_KEY), "lead": "cn-0123456789ab"}
        )
    )
    # Drawn two minutes after the lead's answer, within the slack for the space's clock.
    space.files = {"cont_1": json.dumps({**RESULT_FILE, "generated_at": "2026-12-16T09:07:00Z"})}

    again = network(await get_job(client, first.job_id))
    assert again.network_id is not None
    replaced = await client.call_tool(
        "get_network_people", {"network_id": again.network_id}, raise_on_error=False
    )

    assert error_text(replaced) == REPLACED


async def test_gives_a_lead_no_network_id_when_its_file_cannot_be_read(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = LEAD_ANSWER
    space.files = {}

    lead = network(
        status(
            await client.call_tool(
                "research_lead", {"network_id": network_id(HANDLE_KEY), "lead": "cn-0123456789ab"}
            )
        )
    )

    assert lead.status == "done"
    assert lead.network_id is None


async def test_gives_a_lead_no_network_id_once_its_first_seal_found_no_file(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = LEAD_ANSWER
    space.files = {}
    first = status(
        await client.call_tool(
            "research_lead", {"network_id": network_id(HANDLE_KEY), "lead": "cn-0123456789ab"}
        )
    )
    # Readable again, as another research of the person drew it a minute after the answer.
    space.files = {"cont_1": json.dumps({**RESULT_FILE, "generated_at": "2026-12-16T09:06:00Z"})}

    again = network(await get_job(client, first.job_id))

    assert again.network_id is None


async def test_reads_a_time_without_an_offset_in_a_lead_s_file_as_utc(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = LEAD_ANSWER
    space.files = {"cont_1": json.dumps({**RESULT_FILE, "generated_at": "2026-12-16T09:00:00"})}

    lead = network(
        status(
            await client.call_tool(
                "research_lead", {"network_id": network_id(HANDLE_KEY), "lead": "cn-0123456789ab"}
            )
        )
    )
    assert lead.network_id is not None
    people = await client.call_tool("get_network_people", {"network_id": lead.network_id})

    assert NetworkPeople.model_validate_json(text_of(people.content)).total == 2


async def test_opens_a_lead_s_file_as_it_is_when_its_time_is_not_a_time(
    client: McpClient, space: FakeSpace
) -> None:
    space.answer = LEAD_ANSWER
    space.files = {"cont_1": json.dumps({**RESULT_FILE, "generated_at": ""})}
    lead = network(
        status(
            await client.call_tool(
                "research_lead", {"network_id": network_id(HANDLE_KEY), "lead": "cn-0123456789ab"}
            )
        )
    )
    assert lead.network_id is not None
    space.files = {"cont_1": LATER}

    people = await client.call_tool("get_network_people", {"network_id": lead.network_id})

    assert NetworkPeople.model_validate_json(text_of(people.content)).total == 2


async def test_fails_when_the_result_file_cannot_be_read(
    client: McpClient, space: FakeSpace, server_log: io.StringIO
) -> None:
    space.files = {}

    result = await client.call_tool(
        "get_network_people", {"network_id": network_id(HANDLE_KEY)}, raise_on_error=False
    )

    assert error_text(result) == UNREADABLE
    assert "Could not read a network's result file" in server_log.getvalue()


@pytest.mark.parametrize(
    ("tool", "extra"),
    [
        pytest.param("get_network_people", {}, id="get_network_people"),
        pytest.param("get_research_records", {}, id="get_research_records"),
        pytest.param("get_lead_details", {"lead_id": "cn-0123456789ab"}, id="get_lead_details"),
        pytest.param("show_network", {}, id="show_network"),
    ],
)
async def test_refuses_a_job_id_as_a_network_id(
    client: McpClient, space: FakeSpace, *, tool: str, extra: dict[str, object]
) -> None:
    space.hold = True
    job_id = status(await client.call_tool("research_network", NAMED)).job_id

    result = await client.call_tool(tool, {"network_id": job_id, **extra}, raise_on_error=False)

    assert error_text(result) == UNKNOWN


async def test_refuses_a_network_id_as_a_job_id(client: McpClient, space: FakeSpace) -> None:
    result = await client.call_tool(
        "get_job", {"job_id": network_id(HANDLE_KEY)}, raise_on_error=False
    )

    assert error_text(result).startswith("This is not a job id this server gave")
    assert space.requests == []


async def test_shows_the_network_without_reading_it(client: McpClient, space: FakeSpace) -> None:
    shown = network_id(HANDLE_KEY)

    result = await client.call_tool(
        "show_network", {"network_id": shown, "lead_id": "cn-0123456789ab"}
    )

    assert result.structured_content == {
        "network_id": shown,
        "lead_id": "cn-0123456789ab",
        "credits": None,
    }
    assert space.requests == []


async def test_says_the_map_is_shown_to_a_client_that_declares_apps(
    app_client: McpClient,
) -> None:
    result = await app_client.call_tool("show_network", {"network_id": network_id(HANDLE_KEY)})

    assert text_of(result.content) == (
        "The map of the network is shown to the user. Do not draw it yourself."
    )


async def test_claims_no_map_on_screen_to_a_client_that_declares_no_apps(
    client: McpClient,
) -> None:
    result = await client.call_tool("show_network", {"network_id": network_id(HANDLE_KEY)})

    assert text_of(result.content).startswith(
        "The map is shown to the user if this client displays MCP Apps. Do not draw the network "
        "yourself"
    )


async def test_opens_the_view_only_from_show_progress_and_show_network(client: McpClient) -> None:
    """A host may run a tool that names a view only as an ordinary call, never as a task, so the
    research tools name none.
    """
    views = {tool.name: view_of(tool.meta or {}) for tool in await client.list_tools()}

    assert views == {
        "get_job": None,
        "get_lead_details": None,
        "get_network_people": None,
        "get_research_records": None,
        "research_lead": None,
        "research_network": None,
        "search_web": None,
        "show_network": VIEW_URI,
        "show_progress": VIEW_URI,
    }


async def test_serves_the_view_borderless_with_the_host_s_fonts(client: McpClient) -> None:
    (view,) = await client.read_resource(VIEW_URI)
    [listed] = [r for r in await client.list_resources() if str(r.uri) == VIEW_URI]

    assert isinstance(view, TextResourceContents)
    assert view.mime_type == "text/html;profile=mcp-app"
    assert "get_network_people" in view.text
    assert listed.meta is not None
    assert listed.meta["ui"] == {
        "csp": {"resourceDomains": ["https://assets.claude.ai"]},
        "prefersBorder": False,
    }


def view_of(meta: dict[str, JsonValue]) -> JsonValue:
    ui = meta.get("ui")
    return ui.get("resourceUri") if isinstance(ui, dict) else None
