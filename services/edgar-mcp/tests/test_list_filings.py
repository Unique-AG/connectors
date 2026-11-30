from fastmcp.exceptions import ToolError
import pytest

from tests.conftest import CallTool
from tests.fake_sec import FakeSec


def filings(result: dict[str, object]) -> list[dict[str, object]]:
    listed = result["filings"]
    assert isinstance(listed, list)
    return listed  # pyright: ignore[reportUnknownVariableType]


async def test_lists_8_ks_with_their_item_titles_and_links(call_tool: CallTool) -> None:
    result = await call_tool(
        "list_filings", {"company": "AAPL", "forms": ["8-K"], "since": "2026-01-01"}
    )

    assert filings(result)[1] == {
        "title": "Apple Inc. 8-K, 2026-11-02",
        "accession": "0000320193-26-000024",
        "form": "8-K",
        "filed": "2026-11-02",
        "period": "2026-11-02",
        "items": [
            {"code": "2.02", "title": "Results of Operations and Financial Condition"},
            {"code": "9.01", "title": "Financial Statements and Exhibits"},
        ],
        "description": "8-K",
        "url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/"
        "0000320193-26-000024-index.htm",
        "document_url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/"
        "aapl-20261102.htm",
    }
    assert [filing["filed"] for filing in filings(result)] == [
        "2026-11-09",
        "2026-11-02",
        "2026-04-20",
    ]


async def test_a_form_matches_its_amendments(call_tool: CallTool) -> None:
    result = await call_tool("list_filings", {"company": "320193", "forms": ["10-k"], "limit": 3})

    assert [filing["form"] for filing in filings(result)] == ["10-K", "10-K/A", "10-K"]


async def test_answers_a_form_never_filed_with_a_reason_and_the_forms_it_files(
    call_tool: CallTool,
) -> None:
    result = await call_tool("list_filings", {"company": "AAPL", "forms": ["20-F"]})

    assert filings(result) == []
    assert result["reason"] == "no_matching_filings"
    assert result["form_counts"] == {"8-K": 3, "10-K": 4, "4": 1, "10-Q": 1, "10-K/A": 1}
    assert "Apple Inc. has filed no 20-F" in str(result["notes"])


async def test_reads_older_filings_only_when_the_dates_reach_them(
    call_tool: CallTool, sec: FakeSec
) -> None:
    recent = await call_tool("list_filings", {"company": "AAPL", "since": "2026-01-01"})
    older = await call_tool(
        "list_filings", {"company": "AAPL", "forms": ["10-K"], "until": "2015-12-31"}
    )

    assert recent["more_before"] is None
    assert [filing["accession"] for filing in filings(older)] == [
        "0001193125-15-356351",
        "0001193125-14-383437",
    ]
    assert (
        sec.urls().count("https://data.sec.gov/submissions/CIK0000320193-submissions-001.json") == 1
    )


async def test_says_where_to_page_back_from(call_tool: CallTool) -> None:
    result = await call_tool("list_filings", {"company": "AAPL", "limit": 2})

    assert [filing["filed"] for filing in filings(result)] == ["2026-11-25", "2026-11-09"]
    assert result["more_before"] == "2026-11-03"


async def test_reuses_the_filing_list_for_half_an_hour(call_tool: CallTool, sec: FakeSec) -> None:
    await call_tool("list_filings", {"company": "AAPL", "forms": ["8-K"]})
    await call_tool("list_filings", {"company": "AAPL", "forms": ["10-Q"]})

    assert sec.urls().count("https://data.sec.gov/submissions/CIK0000320193.json") == 1


@pytest.mark.parametrize("company", ["XYZQ", "9999999"])
async def test_points_an_unknown_company_to_find_company(call_tool: CallTool, company: str) -> None:
    with pytest.raises(ToolError, match="Use find_company"):
        await call_tool("list_filings", {"company": company})
