import asyncio
import json
import logging
import time
from typing import cast

from fastmcp import Client
from fastmcp.client.client import CallToolResult
import httpx2
import pytest

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp.tools.get_company_structure import MAX_OFFSET
from tests.conftest import CallTool
from tests.offline_server import BRANCH_UIDS
from tests.offline_server import build_server
from tests.offline_server import fake_upstream_settings
from tests.offline_server import fake_zefix
from tests.offline_server import HEAD
from tests.offline_server import HEAD_CHID
from tests.offline_server import HEAD_UID
from tests.offline_server import MATCHES
from tests.offline_server import NOTICE_ID
from tests.offline_server import OTHER_SEAT
from tests.offline_server import row
from tests.offline_server import uid_of


def page_of(result: CallToolResult) -> contexts.CompanyList:
    return contexts.CompanyList.model_validate(result.structured_content)


def company_of(result: CallToolResult) -> contexts.CompanyDetail:
    return contexts.CompanyDetail.model_validate(result.structured_content)


def structure_of(result: CallToolResult) -> contexts.CompanyStructure:
    return contexts.CompanyStructure.model_validate(result.structured_content)


async def test_search_returns_one_page_with_has_more(call_tool: CallTool) -> None:
    result = await call_tool("search_companies", {"name": "Example", "offset": 20, "limit": 10})

    page = page_of(result)
    assert [company.name for company in page.companies] == [
        f"Example {index} AG" for index in range(20, 30)
    ]
    assert (page.offset, page.has_more, page.total) == (20, True, None)


async def test_search_counts_the_matches_on_the_last_page(call_tool: CallTool) -> None:
    result = await call_tool("search_companies", {"name": "Example", "offset": 40, "limit": 50})

    page = page_of(result)
    assert (page.has_more, page.total) == (False, MATCHES)


async def test_search_names_the_legal_form_in_the_language_asked(call_tool: CallTool) -> None:
    result = await call_tool("search_companies", {"name": "Example", "language": "fr"})

    company = page_of(result).companies[0]
    assert (company.legal_form, company.status) == ("Société anonyme", "active")


async def test_search_sends_the_cantons_register_offices_and_legal_forms() -> None:
    sent: list[dict[str, object]] = []

    def recording(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("search.json"):
            sent.append(cast(dict[str, object], json.loads(request.content)))
        return fake_zefix(request)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(recording))) as client:
        await client.call_tool("search_companies", {"legal_form_ids": [7], "canton": "VS"})

    assert sent == [
        {
            "activeOnly": True,
            "languageKey": "en",
            "maxEntries": 20,
            "legalForms": [7],
            "registryOffices": [600, 621, 626],
        }
    ]


async def test_search_needs_a_name_or_a_legal_form(call_tool: CallTool) -> None:
    result = await call_tool("search_companies", {"canton": "ZH"})

    assert result.is_error
    assert "Give a name, a legal form, or both." in str(result.content)


@pytest.mark.parametrize(
    "arguments",
    [
        {"name": "x"},
        {"name": "Example", "limit": 51},
        {"name": "Example", "offset": 500},
        {"name": "Example", "offset": 460, "limit": 50},
        {"name": "Example", "canton": "XX"},
        {"name": "Example", "language": "es"},
    ],
)
async def test_search_refuses_input_out_of_bounds(
    call_tool: CallTool, arguments: dict[str, object]
) -> None:
    assert (await call_tool("search_companies", arguments)).is_error


async def test_search_allows_offset_up_to_500_and_stops_has_more_at_ceiling() -> None:
    def many_matches(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("search.json"):
            return httpx2.Response(
                200,
                json={"list": [{"name": "Example AG", "ehraid": 1}], "hasMoreResults": True},
            )
        return fake_zefix(request)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(many_matches))) as c:
        mid = await c.call_tool("search_companies", {"name": "Example", "offset": 460, "limit": 20})
        end = await c.call_tool("search_companies", {"name": "Example", "offset": 450, "limit": 50})

    assert (page_of(mid).has_more, page_of(mid).total) == (True, None)
    assert (page_of(end).has_more, page_of(end).total) == (False, None)


@pytest.mark.parametrize("uid", [HEAD_UID, "CHE000000000", "000000000", " che 000 000 000 "])
async def test_gets_a_company_by_uid_in_any_spelling(call_tool: CallTool, uid: str) -> None:
    company = company_of(await call_tool("get_company_by_uid", {"uid": uid}))

    assert (company.name, company.uid, company.chid) == ("Example AG", HEAD_UID, HEAD_CHID)


async def test_a_company_lists_its_relations_capped(call_tool: CallTool) -> None:
    company = company_of(await call_tool("get_company_by_uid", {"uid": HEAD_UID}))

    assert (len(company.branch_offices.items), company.branch_offices.total) == (20, 30)
    assert company.address is not None
    assert (company.address.street, company.address.zip_code, company.address.care_of) == (
        "Examplestrasse 1",
        "8000",
        None,
    )
    assert company.has_taken_over.items[0].status == "deleted"
    assert (company.earlier_names.items, company.earlier_names.total) == (["Example Holding AG"], 1)
    assert company.head_office is None


@pytest.mark.parametrize(
    "uid", ["CHE-000.000.001", "CHE-12.345.678", "example", "CHE-\u0660\u0660\u0660.000.000"]
)
async def test_refuses_a_malformed_uid_before_calling_zefix(uid: str) -> None:
    sent: list[httpx2.Request] = []

    def recording(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return fake_zefix(request)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(recording))) as client:
        result = await client.call_tool("get_company_by_uid", {"uid": uid}, raise_on_error=False)

    assert result.is_error
    assert sent == []


async def test_a_uid_with_two_seats_names_the_other(call_tool: CallTool) -> None:
    company = company_of(await call_tool("get_company_by_uid", {"uid": HEAD_UID}))

    assert company.legal_seat == "Zürich"
    assert [(seat.name, seat.legal_seat) for seat in company.further_head_offices.items] == [
        ("Example SA", "Example Town")
    ]


async def test_a_company_by_chid_names_the_seats_its_uid_lists(call_tool: CallTool) -> None:
    company = company_of(await call_tool("get_company_by_chid", {"chid": HEAD_CHID}))

    assert [(seat.name, seat.legal_seat) for seat in company.further_head_offices.items] == [
        ("Example SA", "Example Town")
    ]


async def test_find_firm_ignores_unrelated_and_uidless_rows() -> None:
    unrelated = row(200, "CHE-000.000.019", "Unrelated AG")
    without_uid = {**row(201, HEAD_UID, "No UID AG"), "uid": None, "uidFormatted": None}

    def noisy_search(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("search.json"):
            return httpx2.Response(200, json={"list": [unrelated, without_uid, HEAD, OTHER_SEAT]})
        return fake_zefix(request)

    async with Client(
        build_server(upstream_transport=httpx2.MockTransport(noisy_search))
    ) as client:
        company = company_of(await client.call_tool("get_company_by_uid", {"uid": HEAD_UID}))

    assert (company.name, company.uid) == ("Example AG", HEAD_UID)
    assert [(seat.name, seat.legal_seat) for seat in company.further_head_offices.items] == [
        ("Example SA", "Example Town")
    ]


async def test_an_unknown_uid_is_a_tool_error(call_tool: CallTool) -> None:
    unknown = uid_of(99_999_999)
    result = await call_tool("get_company_by_uid", {"uid": unknown})

    assert result.is_error
    assert f"No company in Zefix has the UID {unknown}." in str(result.content)
    assert "search_companies" in str(result.content)


@pytest.mark.parametrize("chid", [HEAD_CHID, "CH02030000000", "ch-020-3000000-0"])
async def test_gets_a_company_by_chid(call_tool: CallTool, chid: str) -> None:
    assert company_of(await call_tool("get_company_by_chid", {"chid": chid})).uid == HEAD_UID


@pytest.mark.parametrize("chid", ["CH-020-3000000", "example", "CHE-000.000.000"])
async def test_refuses_a_malformed_chid_before_calling_zefix(chid: str) -> None:
    sent: list[httpx2.Request] = []

    def recording(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return fake_zefix(request)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(recording))) as client:
        result = await client.call_tool("get_company_by_chid", {"chid": chid}, raise_on_error=False)

    assert result.is_error
    assert sent == []


async def test_an_unknown_chid_is_a_tool_error(call_tool: CallTool) -> None:
    unknown = "CH-020-3999999-9"
    result = await call_tool("get_company_by_chid", {"chid": unknown})

    assert result.is_error
    assert f"No company in Zefix has the CH-ID {unknown}." in str(result.content)
    assert "search_companies" in str(result.content)


async def test_masks_unexpected_errors_and_passes_upstream_errors() -> None:
    def crashing(_: httpx2.Request) -> httpx2.Response:
        raise RuntimeError("secret detail")

    def failing(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(crashing))) as client:
        masked = await client.call_tool(
            "get_company_by_uid", {"uid": HEAD_UID}, raise_on_error=False
        )

    async with Client(build_server(upstream_transport=httpx2.MockTransport(failing))) as client:
        upstream = await client.call_tool(
            "get_company_by_uid", {"uid": HEAD_UID}, raise_on_error=False
        )

    assert masked.is_error
    assert "secret detail" not in str(masked.content)
    assert upstream.is_error
    assert "500 Internal Server Error" in str(upstream.content)


async def test_structure_pages_the_branches_with_their_addresses(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_company_structure", {"uid": HEAD_UID, "active_only": False, "offset": 25, "limit": 10}
    )

    structure = structure_of(result)
    assert [branch.uid for branch in structure.branches] == BRANCH_UIDS[25:]
    assert structure.branches[0].address is not None
    assert structure.branches[0].address.town == "Town 25"
    assert (structure.total_branches, structure.has_more) == (30, False)


async def test_structure_names_a_branch_as_its_own_entry_does(call_tool: CallTool) -> None:
    result = await call_tool("get_company_structure", {"uid": HEAD_UID, "limit": 1})

    assert structure_of(result).branches[0].name == "Example AG, branch in Town 1"


async def test_structure_leaves_out_deleted_branches_unless_asked(call_tool: CallTool) -> None:
    active = structure_of(await call_tool("get_company_structure", {"uid": HEAD_UID}))
    every = structure_of(
        await call_tool("get_company_structure", {"uid": HEAD_UID, "active_only": False})
    )

    assert (active.total_branches, active.branches[0].uid) == (29, BRANCH_UIDS[1])
    assert (every.total_branches, every.branches[0].uid) == (30, BRANCH_UIDS[0])


async def test_structure_lists_each_branch_once_and_no_empty_address(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_company_structure", {"uid": HEAD_UID, "active_only": False, "limit": 2}
    )

    structure = structure_of(result)
    assert structure.total_branches == len(BRANCH_UIDS)
    assert structure.branches[0].address is None


def detail_requests(requests: list[httpx2.Request]) -> list[str]:
    return [
        request.url.path
        for request in requests
        if request.url.path.endswith("withoutShabPub.json") and "/firm/1/" not in request.url.path
    ]


async def test_structure_past_the_last_branch_reads_no_branch() -> None:
    sent: list[httpx2.Request] = []

    def recording(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return fake_zefix(request)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(recording))) as client:
        past = await client.call_tool("get_company_structure", {"uid": HEAD_UID, "offset": 29})
        refused = await client.call_tool(
            "get_company_structure",
            {"uid": HEAD_UID, "offset": MAX_OFFSET + 1},
            raise_on_error=False,
        )

    assert (structure_of(past).branches, structure_of(past).has_more) == ([], False)
    assert detail_requests(sent) == []
    assert refused.is_error


async def test_structure_reads_at_most_two_branches_at_once() -> None:
    in_flight = 0
    most = 0

    async def counting(request: httpx2.Request) -> httpx2.Response:
        nonlocal in_flight, most
        in_flight += 1
        most = max(most, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return fake_zefix(request)

    async with Client(build_server(upstream_transport=httpx2.MockTransport(counting))) as client:
        result = await client.call_tool("get_company_structure", {"uid": HEAD_UID, "limit": 25})

    assert len(structure_of(result).branches) == 25
    assert most == 2


async def test_a_branch_zefix_fails_to_give_keeps_the_page_without_its_address(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sent: list[httpx2.Request] = []

    def failing(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        if request.url.path.endswith("/firm/101/withoutShabPub.json"):
            return httpx2.Response(500)
        return fake_zefix(request)

    transport = httpx2.MockTransport(failing)
    with caplog.at_level(logging.WARNING):
        async with Client(build_server(upstream_transport=transport)) as client:
            result = await client.call_tool("get_company_structure", {"uid": HEAD_UID, "limit": 3})
            sent_by_the_call = len(sent)
            await asyncio.sleep(0.05)

    branches = structure_of(result).branches
    assert [branch.address is None for branch in branches] == [True, False, False]
    assert branches[0].uid == BRANCH_UIDS[1]
    assert len(sent) == sent_by_the_call
    structure_warnings = [
        record
        for record in caplog.records
        if record.name == "swiss_registry_mcp.contexts.companies.get_company_structure"
        and record.levelno == logging.WARNING
    ]
    branch_failure, summary = structure_warnings
    assert (branch_failure.getMessage(), branch_failure.exc_info) == (
        "Zefix gave no detail for a branch",
        None,
    )
    assert getattr(branch_failure, "ehraid", None) == 101
    assert str(getattr(branch_failure, "reason", "")).startswith(
        "500 Internal Server Error for GET"
    )
    assert getattr(summary, "failed", None) == 1


async def test_structure_stops_reading_branches_past_the_overall_deadline(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def stalling(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("withoutShabPub.json") and "/firm/1/" not in request.url.path:
            await asyncio.sleep(5)
        return fake_zefix(request)

    server = build_server(
        fake_upstream_settings(total_timeout_seconds=0.1), httpx2.MockTransport(stalling)
    )
    started = time.monotonic()
    with caplog.at_level(logging.WARNING):
        async with Client(server) as client:
            result = await client.call_tool("get_company_structure", {"uid": HEAD_UID, "limit": 6})

    assert time.monotonic() - started < 1
    branches = structure_of(result).branches
    assert len(branches) == 6
    assert all(branch.address is None for branch in branches)
    structure_warnings = [
        record
        for record in caplog.records
        if record.name == "swiss_registry_mcp.contexts.companies.get_company_structure"
        and record.levelno == logging.WARNING
    ]
    timeout, summary = structure_warnings
    assert timeout.getMessage() == "Zefix branch details timed out"
    assert timeout.exc_info is not None
    assert timeout.exc_info[0] is TimeoutError
    assert getattr(summary, "failed", None) == 6


async def test_an_unexpected_failure_cancels_the_other_branch_reads() -> None:
    cancelled = asyncio.Event()

    async def failing(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path.endswith("/firm/101/withoutShabPub.json"):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise
        if path.endswith("/firm/102/withoutShabPub.json"):
            await asyncio.sleep(0.01)
            raise RuntimeError
        return fake_zefix(request)

    transport = httpx2.MockTransport(failing)
    async with Client(build_server(upstream_transport=transport)) as client:
        result = await client.call_tool(
            "get_company_structure", {"uid": HEAD_UID, "limit": 2}, raise_on_error=False
        )

    assert result.is_error
    assert cancelled.is_set()


async def test_search_answers_without_legal_form_names_when_zefix_cannot_list_them(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def slow_legal_forms(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/legalForm"):
            await asyncio.sleep(1)
        return fake_zefix(request)

    server = build_server(
        fake_upstream_settings(total_timeout_seconds=0.05), httpx2.MockTransport(slow_legal_forms)
    )
    with caplog.at_level(logging.WARNING):
        async with Client(server) as client:
            result = await client.call_tool("search_companies", {"name": "Example", "limit": 1})

    company = page_of(result).companies[0]
    assert (company.name, company.legal_form, company.legal_form_id) == ("Example 0 AG", None, 3)
    form_warnings = [
        record
        for record in caplog.records
        if record.name == "swiss_registry_mcp.contexts.legal_forms.list_legal_forms"
        and record.levelno == logging.WARNING
    ]
    assert len(form_warnings) == 1
    assert form_warnings[0].exc_info is not None


async def test_structure_from_a_branch_starts_at_its_head_office(call_tool: CallTool) -> None:
    result = await call_tool("get_company_structure", {"uid": BRANCH_UIDS[3], "limit": 2})

    structure = structure_of(result)
    assert (structure.head_office.uid, structure.has_more) == (HEAD_UID, True)


async def test_structure_from_a_branch_whose_head_office_zefix_lacks_is_an_error() -> None:
    def without_head(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/firm/1/withoutShabPub.json"):
            return httpx2.Response(404)
        return fake_zefix(request)

    async with Client(
        build_server(upstream_transport=httpx2.MockTransport(without_head))
    ) as client:
        result = await client.call_tool(
            "get_company_structure", {"uid": BRANCH_UIDS[3]}, raise_on_error=False
        )

    assert result.is_error
    assert f"head office of {BRANCH_UIDS[3]}" in str(result.content)


async def test_lists_the_legal_forms_in_the_language_asked(call_tool: CallTool) -> None:
    result = await call_tool("list_legal_forms", {"language": "de"})

    assert result.structured_content == {
        "legal_forms": [
            {"id": 3, "name": "Aktiengesellschaft", "short_name": "AG"},
            {"id": 7, "name": "Stiftung", "short_name": None},
        ],
        "source": contexts.ZEFIX_SOURCE,
    }


async def test_a_language_without_a_translation_falls_back_to_german(call_tool: CallTool) -> None:
    result = await call_tool("list_legal_forms", {"language": "it"})

    forms = contexts.LegalFormList.model_validate(result.structured_content)
    assert forms.legal_forms[0].name == "Aktiengesellschaft"


@pytest.mark.parametrize(
    ("tool", "arguments", "rows", "source"),
    [
        ("search_companies", {"name": "Example"}, "companies", contexts.ZEFIX_SOURCE),
        ("get_company_by_uid", {"uid": HEAD_UID}, None, contexts.ZEFIX_SOURCE),
        ("get_company_by_chid", {"chid": HEAD_CHID}, None, contexts.ZEFIX_SOURCE),
        ("get_company_structure", {"uid": HEAD_UID}, "branches", contexts.ZEFIX_SOURCE),
        ("list_legal_forms", {}, "legal_forms", contexts.ZEFIX_SOURCE),
        ("list_company_publications", {"uid": HEAD_UID}, "publications", contexts.SHAB_SOURCE),
        ("get_company_publication", {"publication_id": NOTICE_ID}, None, contexts.SHAB_SOURCE),
    ],
)
async def test_every_tool_names_its_source_once(
    *, call_tool: CallTool, tool: str, arguments: dict[str, object], rows: str | None, source: str
) -> None:
    result = await call_tool(tool, arguments)

    content = cast("dict[str, object]", result.structured_content)
    assert content["source"] == source
    if rows is not None:
        listed = cast("list[dict[str, object]]", content[rows])
        assert listed
        assert all("source" not in row for row in listed)
