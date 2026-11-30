from fastmcp.exceptions import ToolError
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
        "Nothing matched. Only companies and funds with a listed ticker are searched: try "
        "another spelling, the ticker or the CIK."
    ]


async def test_refuses_an_empty_query(call_tool: CallTool) -> None:
    with pytest.raises(ToolError):
        await call_tool("find_company", {"query": "  "})
