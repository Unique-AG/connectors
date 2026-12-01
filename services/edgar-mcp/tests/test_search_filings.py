import base64
from datetime import datetime
from datetime import tzinfo
from importlib import import_module
import logging
from typing import override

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


# The package re-exports the function under the module's name.
SEARCH_MODULE = "edgar_mcp.contexts.search.search_filings"


INSIDER_FORM_FOUR = search_hit(
    0,
    file="form4.xml",
    form="4",
    ciks=["0001999999", "0000320193"],
    display_names=["Doe Jane  (CIK 0001999999)", "Apple Inc.  (CIK 0000320193)"],
    xsl="xslF345X06",
)


def searches(sec: FakeSec) -> list[httpx2.QueryParams]:
    return [request.url.params for request in sec.requests if "q" in request.url.params]


async def test_answers_each_matching_document_with_its_filing_and_links(
    call_tool: CallTool,
) -> None:
    result = await call_tool("search_filings", {"query": '"material weakness"'})

    assert hits(result)[1] == {
        "title": "Apple Inc. 8-K, 2026-11-02 (EX-99.1)",
        "company": {"cik": 320193, "name": "Apple Inc.", "ticker": "AAPL"},
        "filers": [{"cik": 320193, "name": "Apple Inc.", "role": None}],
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


async def test_continues_an_open_ended_search_to_the_day_its_first_page_ended(
    call_tool: CallTool, sec: FakeSec, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FirstDay(datetime):
        @override
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> FirstDay:
            return cls(2026, 6, 30, 23, 59, tzinfo=tz)

    sec.search.hits = [search_hit(number) for number in range(130)]
    arguments: dict[str, object] = {"query": "revenue", "since": "2026-01-01", "limit": 50}
    with monkeypatch.context() as first_day:
        first_day.setattr(import_module(SEARCH_MODULE), "datetime", FirstDay)
        first = await call_tool("search_filings", arguments)
        second = await call_tool("search_filings", arguments | {"cursor": first["next_cursor"]})

    await call_tool("search_filings", arguments | {"cursor": second["next_cursor"]})

    assert [params["enddt"] for params in searches(sec)] == ["2026-06-30", "2026-06-30"]


async def test_refuses_a_cursor_of_another_search(call_tool: CallTool, sec: FakeSec) -> None:
    sec.search.hits = [search_hit(number) for number in range(30)]
    first = await call_tool("search_filings", {"query": "revenue", "limit": 10})

    with pytest.raises(ToolError, match="Invalid cursor"):
        await call_tool(
            "search_filings", {"query": "cash flow", "limit": 10, "cursor": first["next_cursor"]}
        )


async def test_names_the_asked_company_on_a_filing_that_lists_it_after_an_insider(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.hits = [INSIDER_FORM_FOUR]

    found = hits(await call_tool("search_filings", {"query": "sale", "companies": ["AAPL"]}))[0]

    assert found["company"] == {"cik": 320193, "name": "Apple Inc.", "ticker": "AAPL"}
    assert found["title"] == "Apple Inc. 4, 2026-03-02"
    assert found["filers"] == [
        {"cik": 1999999, "name": "Doe Jane", "role": None},
        {"cik": 320193, "name": "Apple Inc.", "role": None},
    ]
    assert str(found["url"]).startswith("https://www.sec.gov/Archives/edgar/data/320193/")


async def test_names_the_first_listed_entity_without_a_companies_filter(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.hits = [INSIDER_FORM_FOUR]

    found = hits(await call_tool("search_filings", {"query": "sale"}))[0]

    assert found["company"] == {"cik": 1999999, "name": "Doe Jane", "ticker": None}
    assert found["title"] == "Doe Jane 4, 2026-03-02"


async def test_keeps_brackets_in_a_name_without_taking_them_for_a_ticker(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.hits = [search_hit(0, display_names=["Northwind Trust (DE)  (CIK 0001234567)"])]

    found = hits(await call_tool("search_filings", {"query": "revenue"}))[0]

    assert found["company"] == {"cik": 1234567, "name": "Northwind Trust (DE)", "ticker": None}


async def test_takes_the_ticker_from_the_ticker_file_not_the_listed_name(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.hits = [
        search_hit(
            0,
            ciks=["0000320193"],
            display_names=["APPLE COMPUTER INC  (AAPL-OLD)  (CIK 0000320193)"],
        )
    ]

    found = hits(await call_tool("search_filings", {"query": "revenue"}))[0]

    assert found["company"] == {"cik": 320193, "name": "APPLE COMPUTER INC", "ticker": "AAPL"}


async def test_cites_an_xml_hit_by_the_sec_rendered_page(call_tool: CallTool, sec: FakeSec) -> None:
    sec.search.hits = [search_hit(0, file="primary_doc.xml", form="4", xsl="xslF345X06")]

    found = hits(await call_tool("search_filings", {"query": "revenue"}))[0]

    assert found["url"] == (
        "https://www.sec.gov/Archives/edgar/data/1234567/000123456726000000/"
        "xslF345X06/primary_doc.xml"
    )
    assert found["document"] == "primary_doc.xml"


async def test_leaves_the_title_of_an_8k_item_not_in_the_table_null(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.hits = [search_hit(0, form="8-K", items=["12"])]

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


@pytest.mark.parametrize("ciks", [[], [""], ["\u00b2"]], ids=["none", "empty", "not_decimal"])
async def test_leaves_out_a_document_listed_without_a_filer(
    call_tool: CallTool, sec: FakeSec, ciks: list[str]
) -> None:
    sec.search.hits = [search_hit(0), search_hit(1, ciks=ciks)]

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


async def test_keeps_the_query_out_of_the_exception_a_failed_search_logs(
    call_tool: CallTool, sec: FakeSec, caplog: pytest.LogCaptureFixture
) -> None:
    sec.search.failure = httpx2.Response(500, json={"message": "Internal server error"})
    caplog.set_level(logging.DEBUG)
    # As mcp_observability's logging sets it: httpx2 logs every request URL at INFO.
    caplog.set_level(logging.WARNING, logger="httpx2")

    with pytest.raises(ToolError):
        await call_tool("search_filings", {"query": "Contoso merger"})

    logged = [caplog.handler.format(record) for record in caplog.records]
    assert any(record.exc_info for record in caplog.records)
    assert not [line for line in logged if "Contoso" in line]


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
