from fastmcp.exceptions import ToolError
import httpx2
import pytest

from tests.conftest import CallTool
from tests.fake_sec import FakeSec


def names(result: dict[str, object]) -> list[tuple[str, object, object]]:
    companies = result["companies"]
    assert isinstance(companies, list)
    return [
        (match["company"]["name"], match["company"]["ticker"], match["kind"])
        for match in companies  # pyright: ignore[reportUnknownVariableType]
    ]


async def test_finds_a_company_by_its_ticker_first(call_tool: CallTool) -> None:
    result = await call_tool("find_company", {"query": "aapl"})

    assert names(result)[0] == ("Apple Inc.", "AAPL", "company")


async def test_finds_a_share_class_written_with_a_dot(call_tool: CallTool) -> None:
    result = await call_tool("find_company", {"query": "BRK.A"})

    assert names(result) == [("BERKSHIRE HATHAWAY INC", "BRK-A", "company")]


async def test_ranks_names_that_start_with_the_query_before_those_containing_it(
    call_tool: CallTool,
) -> None:
    result = await call_tool("find_company", {"query": "bridge"})

    assert names(result) == [("Bridgewater Bancshares Inc", "BWB", "company")]


async def test_lists_a_company_with_several_tickers_once_under_its_main_one(
    call_tool: CallTool,
) -> None:
    result = await call_tool("find_company", {"query": "Alphabet"})

    assert names(result) == [("Alphabet Inc.", "GOOGL", "company")]


async def test_finds_a_company_by_its_cik(call_tool: CallTool) -> None:
    result = await call_tool("find_company", {"query": "789019"})

    assert names(result) == [("MICROSOFT CORP", "MSFT", "company")]


async def test_finds_a_fund_share_class_named_after_its_trust(call_tool: CallTool) -> None:
    result = await call_tool("find_company", {"query": "VTSAX"})

    assert result["companies"] == [
        {
            "company": {"cik": 36405, "name": "VANGUARD INDEX FUNDS", "ticker": "VTSAX"},
            "kind": "fund",
            "series_id": "S000002848",
            "share_class": "C000007806",
        }
    ]


async def test_finds_a_fund_whose_symbol_the_sec_writes_in_lower_case(call_tool: CallTool) -> None:
    result = await call_tool("find_company", {"query": "VFIAX"})

    assert names(result) == [("VANGUARD INDEX FUNDS", "VFIAX", "fund")]


async def test_reads_the_fund_file_only_for_a_query_shaped_like_a_ticker(
    call_tool: CallTool, sec: FakeSec
) -> None:
    await call_tool("find_company", {"query": "Bridgewater Associates"})

    assert "https://www.sec.gov/files/company_tickers_mf.json" not in sec.urls()


async def test_reads_the_ticker_files_once_a_day(call_tool: CallTool, sec: FakeSec) -> None:
    await call_tool("find_company", {"query": "Apple"})
    await call_tool("find_company", {"query": "Microsoft"})

    assert sec.urls().count("https://www.sec.gov/files/company_tickers.json") == 1


async def test_says_nothing_matched_without_raising(call_tool: CallTool) -> None:
    result = await call_tool("find_company", {"query": "Nonexistent Holdings"})

    assert result["companies"] == []
    assert result["notes"] == [
        "Nothing matched. Try another spelling, the full name, the ticker or the CIK."
    ]


async def test_finds_a_filer_without_a_ticker_by_its_name(call_tool: CallTool) -> None:
    result = await call_tool("find_company", {"query": "Bridgewater Associates"})

    assert names(result) == [
        ("Bridgewater Associates, LP", None, "filer"),
        ("Bridgewater Associates Holdings, LLC", None, "filer"),
    ]
    assert result["companies"][0]["company"]["cik"] == 1350694  # pyright: ignore[reportIndexIssue]


async def test_lists_filers_without_a_ticker_after_listed_companies(call_tool: CallTool) -> None:
    result = await call_tool("find_company", {"query": "Bridgewater"})

    assert names(result) == [
        ("Bridgewater Bancshares Inc", "BWB", "company"),
        ("BRIDGEWATER B A JR", None, "filer"),
    ]
    assert result["notes"] == [
        "The SEC's name lookup found 83 filers and gives the best 2. Add more of the name to "
        "narrow it."
    ]


async def test_skips_the_name_lookup_for_an_exact_ticker(call_tool: CallTool, sec: FakeSec) -> None:
    await call_tool("find_company", {"query": "AAPL"})

    assert not [request for request in sec.requests if request.url.host == "efts.sec.gov"]


async def test_answers_listed_companies_when_the_name_lookup_fails(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.lookup_failure = httpx2.Response(503)

    result = await call_tool("find_company", {"query": "Bridgewater"})

    assert names(result) == [("Bridgewater Bancshares Inc", "BWB", "company")]
    assert "name lookup is unavailable" in str(result["notes"])


async def test_says_only_that_the_name_lookup_failed_when_no_listed_filer_matched(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.lookup_failure = httpx2.Response(503)

    result = await call_tool("find_company", {"query": "Northwind Holdings"})

    assert result["companies"] == []
    assert result["notes"] == [
        "The SEC's name lookup is unavailable, so only filers with a listed ticker were "
        "searched. Try again shortly."
    ]


async def test_counts_listed_and_looked_up_filers_together_before_cutting_to_ten(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.search.entities["bridgewater"] = [
        {"_id": str(2_000_000 + number), "_source": {"entity": f"BRIDGEWATER FUND {number}"}}
        for number in range(10)
    ]

    result = await call_tool("find_company", {"query": "Bridgewater"})

    assert len(names(result)) == 10
    assert names(result)[0] == ("Bridgewater Bancshares Inc", "BWB", "company")
    notes = result["notes"]
    assert isinstance(notes, list)
    assert "11 filers matched; the best 10 are listed." in notes


async def test_says_filers_without_a_ticker_were_not_searched_when_many_listed_ones_match(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.answers["https://www.sec.gov/files/company_tickers.json"] = lambda: {
        str(number): {
            "cik_str": 3_000_000 + number,
            "ticker": f"NW{number}",
            "title": f"Northwind {number}",
        }
        for number in range(12)
    }

    result = await call_tool("find_company", {"query": "Northwind"})

    assert len(names(result)) == 10
    assert result["notes"] == [
        "12 filers matched; the best 10 are listed.",
        "Filers without a listed ticker were not searched: add more of the name to include them.",
    ]
    assert not [request for request in sec.requests if request.url.host == "efts.sec.gov"]


async def test_refuses_an_empty_query(call_tool: CallTool) -> None:
    with pytest.raises(ToolError):
        await call_tool("find_company", {"query": "  "})
