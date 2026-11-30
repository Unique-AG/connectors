from fastmcp.exceptions import ToolError
import pytest

from tests.conftest import CallTool
from tests.fake_funds import BROKEN_REPORT
from tests.fake_funds import BROKEN_REPORT_SERIES
from tests.fake_funds import feed_url
from tests.fake_funds import FUND_PAGES
from tests.fake_funds import FUND_SUBMISSIONS
from tests.fake_funds import INTERNATIONAL
from tests.fake_funds import SPY_Q2
from tests.fake_funds import SPY_Q3
from tests.fake_funds import TOTAL_MARKET
from tests.fake_funds import TOTAL_MARKET_Q1_AMENDED
from tests.fake_funds import TOTAL_MARKET_Q2
from tests.fake_funds import TOTAL_MARKET_Q3
from tests.fake_funds import trust_submissions
from tests.fake_sec import FakeSec


@pytest.fixture(autouse=True)
def fund_filings(sec: FakeSec) -> None:
    sec.pages = FUND_PAGES
    for url, submissions in FUND_SUBMISSIONS.items():
        sec.answers[url] = lambda submissions=submissions: submissions


def holdings(result: dict[str, object]) -> list[dict[str, object]]:
    listed = result["holdings"]
    assert isinstance(listed, list)
    return listed  # pyright: ignore[reportUnknownVariableType]


def notes(result: dict[str, object]) -> list[str]:
    listed = result["notes"]
    assert isinstance(listed, list)
    return listed  # pyright: ignore[reportUnknownVariableType]


def filing(result: dict[str, object]) -> dict[str, object]:
    found = result["filing"]
    assert isinstance(found, dict)
    return found  # pyright: ignore[reportUnknownVariableType]


async def test_finds_a_share_class_s_fund_through_its_series(
    call_tool: CallTool, sec: FakeSec
) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "VTI"})

    assert result["fund"] == {
        "name": "EXAMPLE TOTAL MARKET INDEX FUND",
        "series_id": TOTAL_MARKET,
        "trust": {"cik": 36405, "name": "VANGUARD INDEX FUNDS", "ticker": None},
        "tickers": ["VTSAX", "VTI"],
    }
    assert result["quarter"] == "2026-Q3"
    assert filing(result)["accession"] == TOTAL_MARKET_Q3
    assert result["net_assets_usd"] == 1000.0
    assert feed_url(TOTAL_MARKET) in sec.urls()


async def test_lists_the_largest_holdings_first(call_tool: CallTool) -> None:
    result = await call_tool("get_fund_holdings", {"fund": TOTAL_MARKET, "limit": 2})

    assert holdings(result)[0] == {
        "name": "Northwind Traders",
        "title": "NORTHWIND TRADERS",
        "cusip": "123456789",
        "isin": "US1234567890",
        "balance": 1000.0,
        "units": "NS",
        "currency": "USD",
        "exchange_rate": None,
        "value_usd": 500.0,
        "pct_of_net_assets": 50.0,
        "asset_category": "EC",
        "issuer_category": "CORP",
        "country": "US",
    }
    assert [row["value_usd"] for row in holdings(result)] == [500.0, 300.0]
    assert result["holdings_count"] == 3


async def test_pages_through_the_holdings_with_its_cursor(call_tool: CallTool) -> None:
    first = await call_tool("get_fund_holdings", {"fund": "VTI", "limit": 2})
    second = await call_tool(
        "get_fund_holdings", {"fund": "VTI", "limit": 2, "cursor": first["next_cursor"]}
    )

    assert [row["value_usd"] for row in holdings(second)] == [200.0]
    assert second["next_cursor"] is None


async def test_reads_a_series_report_for_an_earlier_quarter(call_tool: CallTool) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "VTI", "quarter": "2026-Q2"})

    assert filing(result)["accession"] == TOTAL_MARKET_Q2
    assert result["net_assets_usd"] == 900.0


async def test_takes_the_newest_original_report_as_the_latest_not_a_later_amendment(
    call_tool: CallTool,
) -> None:
    latest = await call_tool("get_fund_holdings", {"fund": "VTI"})

    assert latest["quarter"] == "2026-Q3"
    assert filing(latest)["accession"] != TOTAL_MARKET_Q1_AMENDED


async def test_reads_a_trust_that_is_one_fund_by_its_ticker(call_tool: CallTool) -> None:
    latest = await call_tool("get_fund_holdings", {"fund": "SPY"})
    earlier = await call_tool("get_fund_holdings", {"fund": "884394", "quarter": "2026-q2"})

    assert latest["fund"] == {
        "name": "EXAMPLE TRUST",
        "series_id": None,
        "trust": {"cik": 884394, "name": "SPDR S&P 500 ETF TRUST", "ticker": "SPY"},
        "tickers": ["SPY"],
    }
    assert filing(latest)["accession"] == SPY_Q3
    assert filing(earlier)["accession"] == SPY_Q2


async def test_asks_for_the_fund_of_a_trust_that_files_for_several(call_tool: CallTool) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "1234600"})

    assert result["reason"] == "several_funds"
    assert "files N-PORT for 2 funds" in str(result["notes"])


async def test_says_at_least_when_the_filing_list_read_ends_before_the_funds_do(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.answers["https://data.sec.gov/submissions/CIK0001234700.json"] = lambda: trust_submissions(
        1234700,
        "EXAMPLE BIG TRUST",
        ticker=None,
        rows=[
            (f"0001234700-26-{number:06}", "2026-11-25", "2026-09-30", "NPORT-P")
            for number in range(40)
        ],
    )

    result = await call_tool("get_fund_holdings", {"fund": "1234700"})

    assert result["reason"] == "several_funds"
    assert "files N-PORT for at least 40 funds" in str(result["notes"])


async def test_does_not_keep_a_page_the_sec_sends_instead_of_a_feed(
    call_tool: CallTool, sec: FakeSec
) -> None:
    for _ in range(2):
        with pytest.raises(ToolError):
            await call_tool("get_fund_holdings", {"fund": "S000999999"})

    assert sec.urls().count(feed_url("S000999999")) == 2


async def test_reads_foreign_currencies_conditional_categories_and_derivatives(
    call_tool: CallTool,
) -> None:
    result = await call_tool("get_fund_holdings", {"fund": INTERNATIONAL, "limit": 10})
    by_name = {row["name"]: row for row in holdings(result)}

    assert (by_name["Contoso KK"]["currency"], by_name["Contoso KK"]["exchange_rate"]) == (
        "JPY",
        159.105,
    )
    assert by_name["Contoso KK"]["cusip"] is None
    assert by_name["Northwind Realty"]["asset_category"] == "OTHER: UNITS"
    assert by_name["Northwind Realty"]["issuer_category"] == "OTHER: REIT"
    future = by_name["S&P500 EMINI FUT Dec26"]
    assert (future["isin"], future["country"], future["issuer_category"]) == (None, None, "OTHER")
    assert by_name["Litware Inc"]["value_usd"] is None
    assert any("unrealized gain or loss" in note for note in notes(result))


async def test_does_not_keep_a_page_the_sec_sends_instead_of_a_report(
    call_tool: CallTool, sec: FakeSec
) -> None:
    for _ in range(2):
        with pytest.raises(ToolError, match="not an N-PORT report"):
            await call_tool("get_fund_holdings", {"fund": BROKEN_REPORT_SERIES})

    report = [url for url in sec.urls() if BROKEN_REPORT.replace("-", "") in url]
    assert len(report) == 2


async def test_answers_a_quarter_without_a_report_with_a_reason(call_tool: CallTool) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "VTI", "quarter": "2025-Q1"})

    assert result["reason"] == "no_matching_filings"
    assert result["filing"] is None


async def test_answers_a_company_that_files_no_n_port_with_a_reason(call_tool: CallTool) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "AAPL"})

    assert result["reason"] == "no_matching_filings"


async def test_points_an_unknown_series_to_find_company(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="Use find_company"):
        await call_tool("get_fund_holdings", {"fund": "S000999999"})
