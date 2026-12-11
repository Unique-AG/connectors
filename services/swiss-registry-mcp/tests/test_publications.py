from uuid import UUID

from fastmcp import Client
import httpx2
import pytest

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp.tools.list_company_publications import MAX_PAGE
from swiss_registry_mcp.upstream import Language
from swiss_registry_mcp.upstream import open_upstream
from tests.conftest import CallTool
from tests.offline_server import build_server
from tests.offline_server import fake_shab
from tests.offline_server import fake_upstream_settings
from tests.offline_server import HEAD_UID
from tests.offline_server import NOTICE_ID
from tests.offline_server import NOTICE_TEXT
from tests.offline_server import publication

PDF = "https://amtsblattportal.ch/api/v1/publications/"


async def test_lists_one_page_of_rows_and_says_whether_more_follow(call_tool: CallTool) -> None:
    result = await call_tool("list_company_publications", {"uid": "CHE000000000", "page_size": 2})

    assert result.structured_content == {
        "publications": [
            {
                "publication_date": "2026-01-09",
                "publication_number": "HR02-1000000001",
                "publication_id": "00000000-0000-4000-8000-000000000001",
                "sub_rubric": "HR02",
                "title": "Change Example AG",
                "pdf_url": f"{PDF}00000000-0000-4000-8000-000000000001/pdf",
            },
            {
                "publication_date": "2026-01-08",
                "publication_number": "HR02-1000000002",
                "publication_id": "00000000-0000-4000-8000-000000000002",
                "sub_rubric": "HR02",
                "title": "Change Example AG",
                "pdf_url": f"{PDF}00000000-0000-4000-8000-000000000002/pdf",
            },
        ],
        "total": 3,
        "has_more": True,
        "source": contexts.SHAB_SOURCE,
    }


async def test_sends_filters_and_uses_language_for_titles() -> None:
    sent: list[httpx2.Request] = []

    def recording(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return fake_shab(request)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(recording))) as client:
        result = await client.call_tool(
            "list_company_publications",
            {
                "uid": HEAD_UID,
                "date_from": "2025-01-01",
                "date_to": "2025-12-31",
                "sub_rubric": "HR02",
                "language": "de",
            },
        )

    assert len(sent) == 1
    params = sent[0].url.params
    assert params["uids"] == HEAD_UID
    assert params["publicationDate.start"] == "2025-01-01"
    assert params["publicationDate.end"] == "2025-12-31"
    assert params["subRubrics"] == "HR02"
    found = contexts.PublicationList.model_validate(result.structured_content)
    assert found.publications[0].title == "Mutation Example AG"


async def test_forwards_date_from_after_date_to_to_shab() -> None:
    sent: list[httpx2.Request] = []

    def recording(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return fake_shab(request)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(recording))) as client:
        result = await client.call_tool(
            "list_company_publications",
            {"uid": HEAD_UID, "date_from": "2025-12-31", "date_to": "2025-01-01"},
        )

    assert not result.is_error
    assert len(sent) == 1
    params = sent[0].url.params
    assert (params["publicationDate.start"], params["publicationDate.end"]) == (
        "2025-12-31",
        "2025-01-01",
    )


async def test_the_last_page_has_no_more(call_tool: CallTool) -> None:
    result = await call_tool(
        "list_company_publications", {"uid": "CHE-000.000.000", "page": 1, "page_size": 2}
    )

    found = contexts.PublicationList.model_validate(result.structured_content)
    assert len(found.publications) == 1
    assert found.has_more is False


@pytest.mark.parametrize(
    ("page", "page_size", "total", "has_more"),
    [
        (399, 25, 15_000, False),
        (399, 1, 401, True),
        (9_998, 1, 15_000, True),
        (9_999, 1, 15_000, False),
        (3_331, 3, 15_000, True),
        (3_332, 3, 15_000, False),
    ],
)
async def test_has_more_stops_at_the_last_page_shab_serves(
    *, page: int, page_size: int, total: int, has_more: bool
) -> None:
    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"content": [publication(1)], "total": total})

    async with open_upstream(fake_upstream_settings(), httpx2.MockTransport(answer)) as upstream:
        found = await contexts.list_company_publications(
            upstream=upstream,
            uid="CHE-000.000.000",
            date_from=None,
            date_to=None,
            sub_rubric=None,
            page=page,
            page_size=page_size,
            language="en",
        )

    assert found.has_more is has_more


async def test_refuses_a_page_past_shab_window_before_calling_shab() -> None:
    sent: list[httpx2.Request] = []

    def recording(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return fake_shab(request)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(recording))) as client:
        refused = await client.call_tool(
            "list_company_publications",
            {"uid": HEAD_UID, "page": 3_333, "page_size": 3},
            raise_on_error=False,
        )
        last = await client.call_tool(
            "list_company_publications", {"uid": HEAD_UID, "page": MAX_PAGE, "page_size": 1}
        )

    assert refused.is_error
    assert "at most 3332" in str(refused.content)
    assert not last.is_error
    assert len(sent) == 1


@pytest.mark.parametrize(
    "arguments",
    [
        {"uid": "CHE-000.000.000", "page_size": 26},
        {"uid": "Example AG"},
        {"uid": "CHE-000.000.001"},
        {"uid": "CHE-000.000.000", "page": MAX_PAGE + 1},
        {"uid": "CHE-000.000.000", "page": 10**30},
        {"uid": "CHE-000.000.000", "sub_rubric": "HR02; DROP"},
    ],
)
async def test_refuses_arguments_out_of_bounds(
    call_tool: CallTool, arguments: dict[str, object]
) -> None:
    assert (await call_tool("list_company_publications", arguments)).is_error


@pytest.mark.parametrize(
    ("language", "titles", "expected"),
    [
        ("fr", {"de": "Mutation", "fr": "Modification"}, "Modification"),
        ("it", {"de": "Mutation", "fr": "Modification"}, "Mutation"),
        ("en", {"fr": "Modification"}, "Modification"),
        ("en", {}, None),
    ],
)
async def test_titles_fall_back_to_german_then_to_any(
    language: Language, titles: dict[str, str], expected: str | None
) -> None:
    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"content": [publication(1, title=titles)], "total": 1})

    async with open_upstream(fake_upstream_settings(), httpx2.MockTransport(answer)) as upstream:
        found = await contexts.list_company_publications(
            upstream=upstream,
            uid="CHE-000.000.000",
            date_from=None,
            date_to=None,
            sub_rubric=None,
            page=0,
            page_size=10,
            language=language,
        )

    assert found.publications[0].title == expected


async def test_reads_a_notice_in_windows_until_the_end(call_tool: CallTool) -> None:
    windows: list[contexts.PublicationText] = []
    offset: int | None = 0
    while offset is not None:
        result = await call_tool(
            "get_company_publication",
            {"publication_id": NOTICE_ID, "offset": offset, "max_chars": 50},
        )
        windows.append(contexts.PublicationText.model_validate(result.structured_content))
        offset = windows[-1].next_offset

    assert all(len(window.text) <= 50 for window in windows)
    assert "".join(window.text for window in windows) == NOTICE_TEXT
    assert windows[-1].model_dump(mode="json") == {
        "text": NOTICE_TEXT[150:],
        "offset": 150,
        "total_chars": len(NOTICE_TEXT),
        "next_offset": None,
        "journal_number": "1234",
        "journal_date": "2026-01-05",
        "capital_nominal": "100000.00",
        "capital_paid": "50000.00",
        "pdf_url": f"{PDF}{NOTICE_ID}/pdf",
        "source": contexts.SHAB_SOURCE,
    }


async def test_a_notice_without_text_reads_as_its_values() -> None:
    body = (
        b"<p><content><debtor><name>Example AG</name></debtor><orderNo>42</orderNo></content></p>"
    )

    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=body)

    async with open_upstream(fake_upstream_settings(), httpx2.MockTransport(answer)) as upstream:
        notice = await contexts.get_company_publication(
            upstream=upstream, publication_id=UUID(NOTICE_ID), offset=0, max_chars=100
        )

    assert notice.text == "debtor/name: Example AG\norderNo: 42"
    assert notice.next_offset is None


async def test_an_unknown_notice_is_an_error(call_tool: CallTool) -> None:
    unknown = "00000000-0000-4000-8000-00000000ffff"
    result = await call_tool("get_company_publication", {"publication_id": unknown})

    assert result.is_error
    assert f"No SHAB notice has the publication id {unknown}." in str(result.content)
    assert "list_company_publications" in str(result.content)
