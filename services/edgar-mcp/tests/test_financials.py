from datetime import datetime
from datetime import UTC

from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import FindMetricsResult
from edgar_mcp.contexts import GetFinancialsResult
from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import Persistence
from tests.conftest import CallTool
from tests.fake_facts import APPLE_FACTS
from tests.fake_facts import EMPTY_FACTS
from tests.fake_facts import entry
from tests.fake_sec import FakeSec
from tests.offline_server import FakeCompanyFactsStore


@pytest.fixture(autouse=True)
def loaded(persistence: Persistence) -> FakeCompanyFactsStore:
    store = persistence.company_facts
    assert isinstance(store, FakeCompanyFactsStore)
    store.entries = {320193: entry(320193, APPLE_FACTS), 884394: entry(884394, EMPTY_FACTS)}
    store.load = CompanyFactsLoad(loaded_file_modified_at=datetime(2026, 11, 28, 6, 12, tzinfo=UTC))
    return store


def financials(result: dict[str, object]) -> GetFinancialsResult:
    return GetFinancialsResult.model_validate(result)


def figures(result: dict[str, object]) -> list[tuple[str, str, float, str]]:
    return [
        (value.metric, value.period_end.isoformat(), value.value, value.accession)
        for value in financials(result).results[0].values
    ]


async def test_gives_apples_revenue_for_its_last_three_fiscal_years(
    call_tool: CallTool, sec: FakeSec
) -> None:
    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert figures(result) == [
        ("revenue", "2026-09-26", 478_834_000_000, "0000320193-26-000026"),
        ("revenue", "2025-09-27", 416_161_000_000, "0000320193-26-000026"),
        ("revenue", "2024-09-28", 391_035_000_000, "0000320193-26-000026"),
    ]
    first = financials(result).results[0].values[0]
    assert first.title == "Apple Inc. revenue, 2025-09-28 to 2026-09-26"
    assert first.url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/"
        "0000320193-26-000026-index.htm"
    )
    assert result["as_of"] == "2026-11-28"
    assert sec.urls() == ["https://www.sec.gov/files/company_tickers.json"]


async def test_resolves_an_alias_period_by_period(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "metrics": ["revenue"], "periods": 10}
    )

    assert [(end, value) for _, end, value, _ in figures(result)][3:] == [
        ("2018-09-29", 265_595_000_000),
        ("2017-09-30", 229_234_000_000),
        ("2016-09-24", 215_639_000_000),
        ("2015-09-26", 233_715_000_000),
    ]
    assert any(
        "us-gaap:Revenues for the periods ending 2018-09-29" in note
        for note in financials(result).notes
    )


async def test_says_a_figure_is_as_last_reported(call_tool: CallTool) -> None:
    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert (
        "Apple Inc. revenue for the periods ending 2024-09-28, 2025-09-27 is as last reported, "
        "in the 10-K filed 2026-11-03, which repeats it; its link is to that filing."
    ) in financials(result).notes


async def test_gives_quarters_as_reported_in_10_qs(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "quarterly"},
    )

    assert figures(result) == [("revenue", "2026-06-27", 98_000_000_000, "0000320193-26-000020")]


async def test_takes_balance_sheet_figures_at_the_fiscal_year_ends(call_tool: CallTool) -> None:
    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["total_assets"]})

    assert [(end, value) for _, end, value, _ in figures(result)] == [
        ("2026-09-26", 404_548_000_000),
        ("2025-09-27", 359_241_000_000),
    ]
    assert financials(result).results[0].values[0].period_start is None


async def test_takes_shares_outstanding_at_the_cover_date(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "metrics": ["shares_outstanding"]}
    )

    assert [(end, value) for _, end, value, _ in figures(result)] == [
        ("2026-10-17", 14_700_000_000)
    ]


async def test_takes_an_xbrl_concept_as_a_metric(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_financials",
        {"companies": ["320193"], "metrics": ["us-gaap:Revenues"], "periods": 4},
    )

    assert figures(result) == [
        ("us-gaap:Revenues", "2018-09-29", 265_595_000_000, "0000320193-18-000145")
    ]


async def test_shows_a_gap_rather_than_an_older_year_for_a_metric_no_longer_reported(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "metrics": ["us-gaap:Revenues"], "periods": 2}
    )

    assert figures(result) == []
    assert [(m.reason, m.message) for m in financials(result).results[0].missing] == [
        (
            "no_data_for_periods",
            "Apple Inc. reported no us-gaap:Revenues for the annual periods ending "
            "2025-09-27, 2026-09-26.",
        )
    ]


async def test_reports_unknown_companies_and_companies_without_data_apart(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_financials", {"companies": ["AAPL", "XYZQ", "SPY"], "metrics": ["revenue"]}
    )

    assert result["not_found"] == [{"company": "XYZQ", "reason": "company_not_found"}]
    spy = financials(result).results[1]
    assert spy.company.ticker == "SPY"
    assert [missing.reason for missing in spy.missing] == ["no_financial_data"]


async def test_tells_a_metric_never_reported_from_one_without_those_periods(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_financials",
        {
            "companies": ["AAPL"],
            "metrics": ["r_and_d", "us-gaap:SalesRevenueNet"],
            "period_type": "quarterly",
        },
    )

    assert [(m.metric, m.reason) for m in financials(result).results[0].missing] == [
        ("r_and_d", "metric_not_reported"),
        ("us-gaap:SalesRevenueNet", "no_data_for_periods"),
    ]


async def test_refuses_a_metric_that_is_neither_an_alias_nor_a_concept(
    call_tool: CallTool,
) -> None:
    with pytest.raises(ToolError, match="Use find_metrics"):
        await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["ebitda"]})


async def test_lists_the_aliases_and_what_a_company_reports(call_tool: CallTool) -> None:
    result = await call_tool("find_metrics", {"company": "AAPL", "query": "revenue"})

    metrics = FindMetricsResult.model_validate(result)
    assert [alias.alias for alias in metrics.aliases] == ["revenue"]
    assert [(c.concept, c.last_period_end.isoformat(), c.aliases) for c in metrics.reported] == [
        (
            "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
            "2026-09-26",
            ["revenue"],
        ),
        ("us-gaap:Revenues", "2018-09-29", ["revenue"]),
        ("us-gaap:SalesRevenueNet", "2017-09-30", ["revenue"]),
    ]


async def test_says_when_a_company_files_no_financial_data(call_tool: CallTool) -> None:
    result = await call_tool("find_metrics", {"company": "SPY"})

    assert result["reason"] == "no_financial_data"
