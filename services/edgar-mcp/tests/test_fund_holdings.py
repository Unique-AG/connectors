from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts.holdings.funds import _titles
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream.nport import parse_nport
from tests.conftest import CallTool
from tests.fake_funds import AMENDED_FEED_SERIES
from tests.fake_funds import BROKEN_REPORT
from tests.fake_funds import BROKEN_REPORT_SERIES
from tests.fake_funds import feed_url
from tests.fake_funds import FULL_FEED_SERIES
from tests.fake_funds import FUND_PAGES
from tests.fake_funds import FUND_SUBMISSIONS
from tests.fake_funds import INTERNATIONAL
from tests.fake_funds import LATE_Q1
from tests.fake_funds import LATE_SERIES
from tests.fake_funds import MONEY_MARKET
from tests.fake_funds import nport
from tests.fake_funds import oldest_report_page
from tests.fake_funds import quarterly_trust
from tests.fake_funds import SAME_DAY_Q3
from tests.fake_funds import SAME_DAY_Q3_AMENDED
from tests.fake_funds import SAME_DAY_SERIES
from tests.fake_funds import SPY_LATE_OLD_SUBMISSIONS
from tests.fake_funds import SPY_NEXT_SUBMISSIONS
from tests.fake_funds import SPY_Q2
from tests.fake_funds import SPY_Q2_AMENDED
from tests.fake_funds import SPY_Q3
from tests.fake_funds import SPY_SUBMISSIONS_URL
from tests.fake_funds import TOTAL_MARKET
from tests.fake_funds import TOTAL_MARKET_AMENDMENT_ONLY_FEED
from tests.fake_funds import TOTAL_MARKET_NEXT_FEED
from tests.fake_funds import TOTAL_MARKET_Q1_AMENDED
from tests.fake_funds import TOTAL_MARKET_Q2
from tests.fake_funds import TOTAL_MARKET_Q2_AMENDED
from tests.fake_funds import TOTAL_MARKET_Q3
from tests.fake_funds import trust_submissions
from tests.fake_sec import FakeSec
from tests.fake_sec import FUND_TICKERS
from tests.offline_server import FakeResponseCache

NEWER_REPORT_NOTE = (
    "A newer N-PORT-P, filed 2026-12-01, was filed after this report's first page; this page "
    "continues the report the cursor began. Call again without `cursor` to read the newer one."
)

TOTAL_MARKET_INDEX = (
    "https://www.sec.gov/Archives/edgar/data/36405/000003640526000700/"
    "0000036405-26-000700-index.htm"
)


@pytest.fixture(autouse=True)
def fund_filings(sec: FakeSec) -> None:
    sec.pages = FUND_PAGES
    for url, submissions in FUND_SUBMISSIONS.items():
        sec.answers[url] = lambda submissions=submissions: submissions


def expire(persistence: Persistence, url: str) -> None:
    """Drops the cached answer to `url`, as its 30 minutes running out would."""
    assert isinstance(persistence.response_cache, FakeResponseCache)
    del persistence.response_cache.responses[url]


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
        "title": "EXAMPLE TOTAL MARKET INDEX FUND NPORT-P 2026-09-30: Northwind Traders "
        "(123456789)",
        "name": "Northwind Traders",
        "security": "NORTHWIND TRADERS",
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
        "url": TOTAL_MARKET_INDEX,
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


async def test_keeps_paging_a_series_latest_report_when_a_newer_one_is_filed_between_pages(
    call_tool: CallTool, sec: FakeSec, persistence: Persistence
) -> None:
    first = await call_tool("get_fund_holdings", {"fund": "VTI", "limit": 2})
    sec.pages = {**FUND_PAGES, feed_url(TOTAL_MARKET): TOTAL_MARKET_NEXT_FEED}
    expire(persistence, feed_url(TOTAL_MARKET))

    second = await call_tool(
        "get_fund_holdings", {"fund": "VTI", "limit": 2, "cursor": first["next_cursor"]}
    )

    assert filing(second)["accession"] == TOTAL_MARKET_Q3
    assert second["quarter"] == "2026-Q3"
    assert [row["value_usd"] for row in holdings(second)] == [200.0]
    assert NEWER_REPORT_NOTE in notes(second)
    assert NEWER_REPORT_NOTE not in notes(first)


async def test_keeps_paging_a_trust_s_latest_report_when_a_newer_one_is_filed_between_pages(
    call_tool: CallTool, sec: FakeSec, persistence: Persistence
) -> None:
    first = await call_tool("get_fund_holdings", {"fund": "SPY", "limit": 1})
    sec.answers[SPY_SUBMISSIONS_URL] = lambda: SPY_NEXT_SUBMISSIONS
    expire(persistence, SPY_SUBMISSIONS_URL)

    second = await call_tool(
        "get_fund_holdings", {"fund": "SPY", "limit": 1, "cursor": first["next_cursor"]}
    )

    assert filing(second)["accession"] == SPY_Q3
    assert [row["value_usd"] for row in holdings(second)] == [200.0]
    assert second["next_cursor"] is None
    assert NEWER_REPORT_NOTE in notes(second)


async def test_pages_a_quarter_s_report_by_its_quarter_when_a_newer_one_is_filed_between_pages(
    call_tool: CallTool, sec: FakeSec, persistence: Persistence
) -> None:
    first = await call_tool("get_fund_holdings", {"fund": "SPY", "quarter": "2026-Q2", "limit": 1})
    sec.answers[SPY_SUBMISSIONS_URL] = lambda: SPY_NEXT_SUBMISSIONS
    expire(persistence, SPY_SUBMISSIONS_URL)

    second = await call_tool(
        "get_fund_holdings",
        {"fund": "SPY", "quarter": "2026-Q2", "limit": 1, "cursor": first["next_cursor"]},
    )

    assert filing(second)["accession"] == SPY_Q2
    assert [row["value_usd"] for row in holdings(second)] == [300.0]
    assert NEWER_REPORT_NOTE not in notes(second)
    with pytest.raises(ToolError, match="Invalid cursor"):
        await call_tool("get_fund_holdings", {"fund": "SPY", "cursor": first["next_cursor"]})


async def test_refuses_a_latest_report_cursor_for_another_fund(call_tool: CallTool) -> None:
    first = await call_tool("get_fund_holdings", {"fund": "SPY", "limit": 1})

    with pytest.raises(ToolError, match="Invalid cursor"):
        await call_tool("get_fund_holdings", {"fund": "VTI", "cursor": first["next_cursor"]})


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


async def test_takes_a_trust_s_latest_period_as_its_latest_not_an_old_one_filed_late(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.answers[SPY_SUBMISSIONS_URL] = lambda: SPY_LATE_OLD_SUBMISSIONS

    result = await call_tool("get_fund_holdings", {"fund": "SPY"})

    assert result["quarter"] == "2026-Q3"
    assert filing(result)["accession"] == SPY_Q3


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


async def test_reads_a_quarter_s_original_before_amendments_filed_in_its_window(
    call_tool: CallTool, sec: FakeSec
) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "VTI", "quarter": "2026-Q3"})

    assert filing(result)["accession"] == TOTAL_MARKET_Q3
    reports = [url for url in sec.urls() if url.endswith("primary_doc.xml")]
    assert len(reports) == 1


async def test_names_a_later_amendment_of_the_report_it_returns(call_tool: CallTool) -> None:
    amended = await call_tool("get_fund_holdings", {"fund": "VTI", "quarter": "2026-Q2"})
    latest = await call_tool("get_fund_holdings", {"fund": "VTI"})

    assert filing(amended)["accession"] == TOTAL_MARKET_Q2
    amendment_notes = [note for note in notes(amended) if "amendment" in note]
    assert amendment_notes == [
        f"The amendment {TOTAL_MARKET_Q2_AMENDED}, filed 2026-11-29, amends this report and is "
        "not included: read it with get_filing."
    ]
    assert not any("amendment" in note for note in notes(latest))


async def test_says_so_when_an_amendment_answers_for_an_original_older_than_the_feed(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages = {**FUND_PAGES, feed_url(TOTAL_MARKET): TOTAL_MARKET_AMENDMENT_ONLY_FEED}

    result = await call_tool("get_fund_holdings", {"fund": "VTI", "quarter": "2026-Q2"})

    assert filing(result)["accession"] == TOTAL_MARKET_Q2_AMENDED
    assert (
        f"This is the amendment {TOTAL_MARKET_Q2_AMENDED}, filed 2026-08-29: the original report "
        "for this period was not among the filings read."
    ) in notes(result)


async def test_names_a_trust_s_later_amendment_from_its_filing_list(call_tool: CallTool) -> None:
    amended = await call_tool("get_fund_holdings", {"fund": "SPY", "quarter": "2026-Q2"})

    assert filing(amended)["accession"] == SPY_Q2
    assert any(SPY_Q2_AMENDED in note for note in notes(amended))


async def test_finds_a_report_filed_after_its_window_when_a_later_quarter_s_is_newer(
    call_tool: CallTool,
) -> None:
    result = await call_tool("get_fund_holdings", {"fund": LATE_SERIES, "quarter": "2026-Q1"})

    assert result["reason"] is None
    assert filing(result)["accession"] == LATE_Q1


async def test_names_an_amendment_filed_on_the_day_of_the_report(call_tool: CallTool) -> None:
    result = await call_tool("get_fund_holdings", {"fund": SAME_DAY_SERIES})

    assert filing(result)["accession"] == SAME_DAY_Q3
    assert (
        f"The amendment {SAME_DAY_Q3_AMENDED}, filed 2026-11-26, amends this report and is not "
        "included: read it with get_filing."
    ) in notes(result)


def test_numbers_a_holding_whose_name_reads_like_another_s_numbered_title() -> None:
    plain = "<invstOrSec><name>ABC</name><title>ABC</title><cusip>N/A</cusip></invstOrSec>"
    literal = "<invstOrSec><name>ABC, row 1</name><title>ABC</title><cusip>N/A</cusip></invstOrSec>"
    report = parse_nport(
        nport(series=None, period="2026-09-30", net_assets=1.0, holdings=[plain, plain, literal])
    )

    titles = _titles(report.holdings, prefix="F")

    assert titles == ["F: ABC, row 1", "F: ABC, row 2", "F: ABC, row 1, row 3"]


async def test_does_not_keep_a_cut_report_that_starts_like_one(
    call_tool: CallTool, sec: FakeSec
) -> None:
    report = next(url for url in FUND_PAGES if url.endswith("000003640526000700/primary_doc.xml"))
    sec.pages = {**FUND_PAGES, report: FUND_PAGES[report][:-40]}

    with pytest.raises(ToolError, match="not an N-PORT report"):
        await call_tool("get_fund_holdings", {"fund": "VTI"})
    sec.pages = FUND_PAGES
    result = await call_tool("get_fund_holdings", {"fund": "VTI"})

    assert filing(result)["accession"] == TOTAL_MARKET_Q3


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
    assert str(future["title"]).endswith(": S&P500 EMINI FUT Dec26 (ESZ6)")
    assert by_name["Litware Inc"]["value_usd"] is None
    assert any("unrealized gain or loss" in note for note in notes(result))


async def test_gives_each_holding_a_title_unique_in_the_report(call_tool: CallTool) -> None:
    result = await call_tool("get_fund_holdings", {"fund": INTERNATIONAL, "limit": 10})
    titles = [str(row["title"]) for row in holdings(result)]

    assert len(set(titles)) == len(titles) == 6
    assert [title for title in titles if "Fabrikam" in title] == [
        "EXAMPLE INTERNATIONAL INDEX FUND NPORT-P 2026-07-31: Fabrikam Inc (111111111), row 4",
        "EXAMPLE INTERNATIONAL INDEX FUND NPORT-P 2026-07-31: Fabrikam Inc (111111111), row 5",
    ]
    assert {row["url"] for row in holdings(result)} == {filing(result)["url"]}


async def test_does_not_keep_a_page_the_sec_sends_instead_of_a_report(
    call_tool: CallTool, sec: FakeSec
) -> None:
    for _ in range(2):
        with pytest.raises(ToolError, match="not an N-PORT report"):
            await call_tool("get_fund_holdings", {"fund": BROKEN_REPORT_SERIES})

    report = [url for url in sec.urls() if BROKEN_REPORT.replace("-", "") in url]
    assert len(report) == 2


async def test_keeps_the_fund_and_says_a_quarter_s_report_is_not_filed_yet(
    call_tool: CallTool,
) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "VTI", "quarter": "2026-Q4"})

    assert result["fund"] == {
        "name": "EXAMPLE TOTAL MARKET INDEX FUND",
        "series_id": TOTAL_MARKET,
        "trust": {"cik": 36405, "name": "VANGUARD INDEX FUNDS", "ticker": None},
        "tickers": ["VTSAX", "VTI"],
    }
    assert (result["reason"], result["quarter"], result["filing"]) == (
        "no_matching_filings",
        "2026-Q4",
        None,
    )
    assert notes(result) == [
        "EXAMPLE TOTAL MARKET INDEX FUND's N-PORT-P for 2026-Q4 is due within 60 days of its "
        "fiscal quarter's end, by 2027-03-01 at the latest, and has not been filed. Its latest "
        "is for 2026-09-30."
    ]


async def test_says_a_quarter_comes_before_a_series_first_report(call_tool: CallTool) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "VTI", "quarter": "2025-Q1"})

    assert result["reason"] == "no_matching_filings"
    assert result["fund"]["series_id"] == TOTAL_MARKET  # pyright: ignore[reportIndexIssue]
    assert notes(result) == [
        "EXAMPLE TOTAL MARKET INDEX FUND filed no N-PORT-P for 2025-Q1: its first public one was "
        "filed 2026-08-28."
    ]


async def test_does_not_answer_no_report_before_the_feed_s_oldest_filing(
    call_tool: CallTool, sec: FakeSec
) -> None:
    folder = "https://www.sec.gov/Archives/edgar/data/36405"
    newest = f"{folder}/000003640526000001/primary_doc.xml"
    sec.pages = {**FUND_PAGES, newest: FUND_PAGES[f"{folder}/000003640526000700/primary_doc.xml"]}

    result = await call_tool("get_fund_holdings", {"fund": FULL_FEED_SERIES, "quarter": "2026-Q1"})

    assert result["reason"] == "not_searched"
    assert "go back to 2026-10-11; older ones were not read" in notes(result)[0]


async def test_answers_not_searched_when_the_feed_read_holds_only_amendments(
    call_tool: CallTool,
) -> None:
    result = await call_tool("get_fund_holdings", {"fund": AMENDED_FEED_SERIES})

    assert result["reason"] == "not_searched"
    assert notes(result) == [
        f"The series {AMENDED_FEED_SERIES} of VANGUARD INDEX FUNDS: its 40 newest N-PORT filings, "
        "back to 2026-10-11, are all amendments; older ones, its N-PORT-P among them, were not "
        "read."
    ]


async def test_points_a_money_market_series_to_n_mfp(call_tool: CallTool, sec: FakeSec) -> None:
    tickers = {
        **FUND_TICKERS,
        "data": [*FUND_TICKERS["data"], [1234900, MONEY_MARKET, "C1", "XMMXX"]],
    }
    sec.answers["https://www.sec.gov/files/company_tickers_mf.json"] = lambda: tickers

    result = await call_tool("get_fund_holdings", {"fund": "XMMXX"})

    assert result["fund"] == {
        "name": None,
        "series_id": MONEY_MARKET,
        "trust": {"cik": 1234900, "name": "EXAMPLE MONEY MARKET TRUST", "ticker": None},
        "tickers": ["XMMXX"],
    }
    assert result["reason"] == "no_matching_filings"
    assert "files Form N-MFP instead" in notes(result)[0]


async def test_finds_a_trust_s_report_older_than_its_newest_forty(
    call_tool: CallTool, sec: FakeSec
) -> None:
    submissions, oldest = quarterly_trust(1234800, "EXAMPLE LONG LIVED TRUST", quarters=46)
    sec.answers["https://data.sec.gov/submissions/CIK0001234800.json"] = lambda: submissions
    sec.pages = {**FUND_PAGES, **oldest_report_page(1234800, oldest, period="2015-06-30")}

    result = await call_tool("get_fund_holdings", {"fund": "1234800", "quarter": "2015-Q2"})

    assert result["reason"] is None
    assert filing(result)["accession"] == oldest


async def test_never_says_a_trust_filed_no_report_while_later_filings_went_unread(
    call_tool: CallTool, sec: FakeSec
) -> None:
    submissions, _ = quarterly_trust(1234800, "EXAMPLE LONG LIVED TRUST", quarters=110)
    sec.answers["https://data.sec.gov/submissions/CIK0001234800.json"] = lambda: submissions

    result = await call_tool("get_fund_holdings", {"fund": "1234800", "quarter": "1998-Q4"})

    assert result["reason"] == "not_searched"
    assert notes(result)[0] == (
        "EXAMPLE LONG LIVED TRUST's N-PORT-P for 1998-Q4 was not found among the filings read."
    )


async def test_asks_for_the_fund_of_a_trust_whose_funds_end_quarters_in_other_months(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.answers["https://data.sec.gov/submissions/CIK0001234700.json"] = lambda: trust_submissions(
        1234700,
        "EXAMPLE STAGGERED TRUST",
        ticker=None,
        rows=[
            (
                f"0001234700-26-{month:06}",
                f"2026-{month + 1:02}-25",
                f"2026-{month:02}-28",
                "NPORT-P",
            )
            for month in range(9, 1, -1)
        ],
    )

    result = await call_tool("get_fund_holdings", {"fund": "1234700"})

    assert result["reason"] == "several_funds"
    assert "files N-PORT for several funds" in notes(result)[0]


async def test_says_a_trust_s_quarter_is_not_filed_yet_and_names_its_latest(
    call_tool: CallTool,
) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "SPY", "quarter": "2026-Q4"})

    assert result["reason"] == "no_matching_filings"
    assert result["fund"]["name"] == "SPDR S&P 500 ETF TRUST"  # pyright: ignore[reportIndexIssue]
    assert "Its latest is for 2026-09-30." in notes(result)[0]


async def test_answers_a_company_that_files_no_n_port_with_a_reason(call_tool: CallTool) -> None:
    result = await call_tool("get_fund_holdings", {"fund": "AAPL"})

    assert result["reason"] == "no_matching_filings"
    assert "has filed no N-PORT-P" in notes(result)[0]


async def test_points_an_unknown_series_to_find_company(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="Use find_company"):
        await call_tool("get_fund_holdings", {"fund": "S000999999"})


async def test_does_not_call_a_fund_with_a_ticker_unknown_when_the_sec_sends_a_page(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages = {**FUND_PAGES, feed_url(TOTAL_MARKET): FUND_PAGES[feed_url("S000999999")]}

    with pytest.raises(ToolError, match="instead of the fund's filing feed"):
        await call_tool("get_fund_holdings", {"fund": "VTI"})
