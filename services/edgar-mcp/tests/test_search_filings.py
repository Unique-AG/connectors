import base64
import logging

from fastmcp.exceptions import ToolError
import httpx2
import pytest

from tests.conftest import CallTool
from tests.fake_search import search_hit
from tests.fake_sec import FakeSec


def hits(result: dict[str, object]) -> list[dict[str, object]]:
    found = result["hits"]
    assert isinstance(found, list)
    return found  # pyright: ignore[reportUnknownVariableType]


def searches(sec: FakeSec) -> list[httpx2.QueryParams]:
    return [request.url.params for request in sec.requests if "q" in request.url.params]


async def test_answers_each_matching_document_with_its_filing_and_links(
    call_tool: CallTool,
) -> None:
    result = await call_tool("search_filings", {"query": '"material weakness"'})

    assert hits(result)[1] == {
        "title": "Apple Inc. 8-K, 2026-11-02 (EX-99.1)",
        "company": {"cik": 320193, "name": "Apple Inc.", "ticker": "AAPL"},
        "accession": "0000320193-26-000024",
        "form": "8-K",
        "filed": "2026-11-02",
        "period": "2026-11-02",
        "items": [
            {"code": "2.02", "title": "Results of Operations and Financial Condition"},
            {"code": "9.01", "title": "Financial Statements and Exhibits"},
        ],
        "document": "a8-kex991q4202609262026.htm",
        "document_type": "EX-99.1",
        "description": "EX-99.1",
        "url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/"
        "a8-kex991q4202609262026.htm",
        "filing_url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/"
        "0000320193-26-000024-index.htm",
    }
    assert hits(result)[0]["title"] == "Apple Inc. 10-K, 2026-11-03"
    assert result["total"] == 2
    assert result["total_is_exact"] is True
    assert result["next_cursor"] is None


async def test_passes_the_filters_to_the_sec(call_tool: CallTool, sec: FakeSec) -> None:
    await call_tool(
        "search_filings",
        {
            "query": "going concern",
            "companies": ["AAPL", "789019"],
            "forms": ["10-k", "8-K"],
            "since": "2025-01-01",
            "until": "2026-06-30",
        },
    )

    assert dict(searches(sec)[0]) == {
        "q": "going concern",
        "ciks": "0000320193,0000789019",
        "forms": "10-K,8-K",
        "startdt": "2025-01-01",
        "enddt": "2026-06-30",
    }


async def test_searches_a_form_with_its_amendments_when_both_are_listed(
    call_tool: CallTool, sec: FakeSec
) -> None:
    await call_tool("search_filings", {"query": "material weakness", "forms": ["10-K", "10-K/A"]})

    assert searches(sec)[0]["forms"] == "10-K"


async def test_searches_amendments_listed_alone_as_given(call_tool: CallTool, sec: FakeSec) -> None:
    await call_tool("search_filings", {"query": "material weakness", "forms": ["10-k/a", "8-K/A"]})

    assert searches(sec)[0]["forms"] == "10-K/A,8-K/A"


async def test_refuses_an_amendment_listed_with_another_form_instead_of_answering_no_matches(
    call_tool: CallTool, sec: FakeSec
) -> None:
    with pytest.raises(ToolError, match="Search 8-K/A apart from 10-K"):
        await call_tool(
            "search_filings", {"query": "material weakness", "forms": ["10-K", "8-K/A"]}
        )

    assert searches(sec) == []


async def test_pages_through_the_hits_with_its_cursor(call_tool: CallTool, sec: FakeSec) -> None:
    sec.search.hits = [search_hit(number) for number in range(130)]
    arguments: dict[str, object] = {"query": "revenue", "limit": 50}

    pages = [await call_tool("search_filings", arguments)]
    while (cursor := pages[-1]["next_cursor"]) is not None:
        pages.append(await call_tool("search_filings", arguments | {"cursor": cursor}))

    accessions = [hit["accession"] for page in pages for hit in hits(page)]
    assert accessions == [f"0001234567-26-{number:06}" for number in range(130)]
    assert [params.get("from") for params in searches(sec)] == [None, "100"]


async def test_refuses_a_cursor_of_another_search(call_tool: CallTool, sec: FakeSec) -> None:
    sec.search.hits = [search_hit(number) for number in range(30)]
    first = await call_tool("search_filings", {"query": "revenue", "limit": 10})

    with pytest.raises(ToolError, match="Invalid cursor"):
        await call_tool(
            "search_filings", {"query": "cash flow", "limit": 10, "cursor": first["next_cursor"]}
        )


async def test_cites_an_xml_hit_by_the_sec_rendered_page(call_tool: CallTool, sec: FakeSec) -> None:
    form_four = search_hit(0, file="primary_doc.xml", form="4")
    source = form_four["_source"]
    assert isinstance(source, dict)
    sec.search.hits = [form_four | {"_source": source | {"xsl": "xslF345X06"}}]

    found = hits(await call_tool("search_filings", {"query": "revenue"}))[0]

    assert found["url"] == (
        "https://www.sec.gov/Archives/edgar/data/1234567/000123456726000000/"
        "xslF345X06/primary_doc.xml"
    )
    assert found["document"] == "primary_doc.xml"


async def test_leaves_the_title_of_an_8k_item_not_in_the_table_null(
    call_tool: CallTool, sec: FakeSec
) -> None:
    old_eight_k = search_hit(0, form="8-K")
    source = old_eight_k["_source"]
    assert isinstance(source, dict)
    sec.search.hits = [old_eight_k | {"_source": source | {"items": ["12"]}}]

    found = hits(await call_tool("search_filings", {"query": "revenue"}))[0]

    assert found["items"] == [{"code": "12", "title": None}]


async def test_refuses_a_cursor_whose_offset_is_not_ascii_digits(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.hits = [search_hit(number) for number in range(30)]
    first = await call_tool("search_filings", {"query": "revenue", "limit": 10})
    cursor = first["next_cursor"]
    assert isinstance(cursor, str)
    fingerprint = base64.urlsafe_b64decode(cursor).decode().split("|")[0]
    forged = base64.urlsafe_b64encode(f"{fingerprint}|\u00b2".encode()).decode()

    with pytest.raises(ToolError, match="Invalid cursor"):
        await call_tool("search_filings", {"query": "revenue", "limit": 10, "cursor": forged})


async def test_leaves_out_a_document_listed_without_a_filer(
    call_tool: CallTool, sec: FakeSec
) -> None:
    orphan = search_hit(1)
    source = orphan["_source"]
    assert isinstance(source, dict)
    sec.search.hits = [search_hit(0), orphan | {"_source": source | {"ciks": []}}]

    result = await call_tool("search_filings", {"query": "revenue"})

    assert [hit["accession"] for hit in hits(result)] == ["0001234567-26-000000"]


async def test_answers_nothing_matched_with_a_reason(call_tool: CallTool, sec: FakeSec) -> None:
    sec.search.hits = []

    result = await call_tool("search_filings", {"query": "zyxwvut"})

    assert hits(result) == []
    assert result["reason"] == "no_matches"


async def test_says_when_more_match_than_the_sec_pages(call_tool: CallTool, sec: FakeSec) -> None:
    sec.search.total_is_exact = False

    result = await call_tool("search_filings", {"query": "revenue"})

    assert result["total_is_exact"] is False
    assert "Narrow the search" in str(result["notes"])


@pytest.mark.parametrize(
    "failure",
    [
        httpx2.Response(500, json={"message": "Internal server error"}),
        httpx2.Response(200, json={"errorType": "ResponseError", "errorMessage": "too large"}),
    ],
)
async def test_answers_a_failed_search_as_unavailable_not_as_no_matches(
    call_tool: CallTool, sec: FakeSec, failure: httpx2.Response
) -> None:
    sec.search.failure = failure

    with pytest.raises(ToolError, match="full-text search is unavailable"):
        await call_tool("search_filings", {"query": "revenue"})


async def test_tries_again_after_an_error_the_sec_sent_as_a_success(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.failure = httpx2.Response(200, json={"errorType": "ResponseError"})
    with pytest.raises(ToolError):
        await call_tool("search_filings", {"query": "revenue"})
    sec.search.failure = None

    result = await call_tool("search_filings", {"query": "revenue"})

    assert len(hits(result)) == 2


async def test_reuses_a_search_for_half_an_hour(call_tool: CallTool, sec: FakeSec) -> None:
    await call_tool("search_filings", {"query": "revenue"})
    await call_tool("search_filings", {"query": "revenue"})

    assert len(searches(sec)) == 1


async def test_keeps_the_query_out_of_its_log_lines_and_error(
    call_tool: CallTool, sec: FakeSec, caplog: pytest.LogCaptureFixture
) -> None:
    sec.search.failure = httpx2.Response(404, text="no index for Northwind Holdings")
    caplog.set_level(logging.DEBUG, logger="edgar_mcp")

    with pytest.raises(ToolError) as raised:
        await call_tool("search_filings", {"query": '"Northwind Holdings" acquisition'})

    own_lines = [record for record in caplog.records if record.name.startswith("edgar_mcp")]
    assert own_lines
    assert "Northwind" not in str([vars(record) for record in own_lines])
    assert "Northwind" not in str(raised.value)
