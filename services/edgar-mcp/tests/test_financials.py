from datetime import datetime
from datetime import UTC

from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import FindMetricsResult
from edgar_mcp.contexts import GetFinancialsResult
from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import Persistence
from tests.conftest import CallTool
from tests.fake_facts import annual
from tests.fake_facts import apple_facts
from tests.fake_facts import concept
from tests.fake_facts import EMPTY_FACTS
from tests.fake_facts import entry
from tests.fake_facts import fact
from tests.fake_facts import TEN_KS
from tests.fake_sec import FakeSec
from tests.offline_server import FakeCompanyFactsStore


@pytest.fixture(autouse=True)
def loaded(persistence: Persistence) -> FakeCompanyFactsStore:
    store = persistence.company_facts
    assert isinstance(store, FakeCompanyFactsStore)
    store.entries = {320193: entry(320193, apple_facts()), 884394: entry(884394, EMPTY_FACTS)}
    store.load = CompanyFactsLoad(loaded_file_modified_at=datetime(2026, 11, 28, 6, 12, tzinfo=UTC))
    return store


def financials(result: dict[str, object]) -> GetFinancialsResult:
    return GetFinancialsResult.model_validate(result)


def figures(result: dict[str, object]) -> list[tuple[str, str, float, str]]:
    return [
        (value.metric, value.period_end.isoformat(), value.value, value.accession)
        for value in financials(result).values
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
    first = financials(result).values[0]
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

    assert [(end, value) for _, end, value, _ in figures(result)][4:] == [
        ("2022-09-24", 394_328_000_000),
        ("2018-09-29", 265_595_000_000),
        ("2017-09-30", 229_234_000_000),
        ("2016-09-24", 215_639_000_000),
        ("2015-09-26", 233_715_000_000),
        ("2014-09-27", 182_795_000_000),
    ]
    assert any(
        "us-gaap:Revenues for the periods ending 2016-09-24, 2017-09-30, 2018-09-29" in note
        for note in financials(result).notes
    )


async def test_says_a_figure_is_as_last_reported(call_tool: CallTool) -> None:
    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert (
        "Apple Inc. revenue for the periods ending 2024-09-28, 2025-09-27 is as last reported, "
        "in a later filing that repeats it; each figure links to the filing it comes from."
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
    assert financials(result).values[0].period_start is None


async def test_takes_shares_outstanding_at_the_cover_date(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "metrics": ["shares_outstanding"]}
    )

    assert [(end, value) for _, end, value, _ in figures(result)] == [
        ("2026-10-17", 14_700_000_000),
        ("2025-10-17", 14_840_000_000),
    ]


async def test_takes_an_xbrl_concept_as_a_metric(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_financials",
        {"companies": ["320193"], "metrics": ["us-gaap:Revenues"], "periods": 10},
    )

    assert figures(result) == [
        ("us-gaap:Revenues", "2018-09-29", 265_595_000_000, "0000320193-18-000145"),
        ("us-gaap:Revenues", "2017-09-30", 229_234_000_000, "0000320193-18-000145"),
        ("us-gaap:Revenues", "2016-09-24", 215_639_000_000, "0000320193-18-000145"),
    ]


async def test_shows_a_gap_rather_than_an_older_year_for_a_metric_no_longer_reported(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "metrics": ["us-gaap:Revenues"], "periods": 2}
    )

    assert figures(result) == []
    assert [(m.reason, m.message) for m in financials(result).missing] == [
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
    answer = financials(result)
    spy = answer.companies[1]
    assert spy.ticker == "SPY"
    assert [(m.cik, m.reason) for m in answer.missing] == [(spy.cik, "no_financial_data")]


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

    assert [(m.metric, m.reason) for m in financials(result).missing] == [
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


def load(persistence: Persistence, facts: dict[str, object]) -> None:
    store = persistence.company_facts
    assert isinstance(store, FakeCompanyFactsStore)
    store.entries[320193] = entry(320193, facts)


async def test_keeps_a_stray_fact_of_another_concept_from_replacing_one_year(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_KS["2025-09-27"]
    stray = fact("2025-09-27", 2_040_000_000, accession, start="2024-09-29", filed=filed)
    load(persistence, apple_facts(Revenues=concept("Revenues", "USD", [stray])))

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert [value for _, _, value, _ in figures(result)] == [
        478_834_000_000,
        416_161_000_000,
        391_035_000_000,
    ]


async def test_ignores_a_period_ending_after_its_filing(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_KS["2026-09-26"]
    declared_ahead = fact("2027-03-31", 0.26, accession, start="2026-04-01", filed=filed)
    load(
        persistence,
        apple_facts(
            CommonStockDividendsPerShareDeclared=concept(
                "Dividends declared", "USD/shares", [declared_ahead]
            )
        ),
    )

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert [end for _, end, _, _ in figures(result)] == ["2026-09-26", "2025-09-27", "2024-09-28"]
    assert financials(result).missing == []


async def test_answers_no_revenue_for_a_bank_whose_contract_revenue_is_its_fees(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_KS["2026-09-26"]
    interest = fact("2026-09-26", 6_950_000_000, accession, start="2025-09-28", filed=filed)
    fees = fact("2026-09-26", 1_660_000_000, accession, start="2025-09-28", filed=filed)
    load(
        persistence,
        apple_facts(
            Revenues=concept("Revenues", "USD", []),
            SalesRevenueNet=concept("Sales", "USD", []),
            RevenueFromContractWithCustomerExcludingAssessedTax=concept("Fees", "USD", [fees]),
            InterestIncomeExpenseNet=concept("Net interest income", "USD", [interest]),
        ),
    )

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert figures(result) == []
    missing = financials(result).missing
    assert [(m.reason, "contract revenue covers fees alone" in m.message) for m in missing] == [
        ("metric_not_reported", True)
    ]


async def test_counts_a_16_week_quarter(call_tool: CallTool, persistence: Persistence) -> None:
    first_quarter = fact(
        "2026-05-23",
        45_000_000_000,
        "0000320193-26-000012",
        start="2026-02-01",
        form="10-Q",
        filed="2026-06-20",
    )
    load(persistence, apple_facts(Revenues=concept("Revenues", "USD", [first_quarter])))

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "quarterly", "periods": 2},
    )

    assert [end for _, end, _, _ in figures(result)] == ["2026-06-27", "2026-05-23"]


async def test_warns_that_a_split_makes_per_share_figures_incomparable(call_tool: CallTool) -> None:
    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["eps_diluted"]})

    assert [value for _, _, value, _ in figures(result)] == [8.95, 7.46, 6.08]
    assert any("stock split" in note for note in financials(result).notes)


async def test_says_the_company_facts_are_not_loaded_yet(
    call_tool: CallTool, loaded: FakeCompanyFactsStore
) -> None:
    loaded.load = CompanyFactsLoad()

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert result["as_of"] is None
    assert [m.reason for m in financials(result).missing] == ["not_loaded"]


async def test_refuses_a_call_for_more_than_150_figures(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="up to 160 figures"):
        await call_tool(
            "get_financials",
            {
                "companies": ["AAPL", "SPY"],
                "metrics": ["revenue", "net_income", "total_assets", "cash"],
                "periods": 20,
            },
        )


async def test_answers_no_revenue_for_a_bank_whose_fees_show_only_in_an_earlier_year(
    call_tool: CallTool, persistence: Persistence
) -> None:
    latest, latest_filed = TEN_KS["2026-09-26"]
    earlier, earlier_filed = TEN_KS["2025-09-27"]
    interest = [
        fact("2026-09-26", 6_950_000_000, latest, start="2025-09-28", filed=latest_filed),
        fact("2025-09-27", 5_800_000_000, earlier, start="2024-09-29", filed=earlier_filed),
    ]
    fees = fact("2025-09-27", 577_000_000, earlier, start="2024-09-29", filed=earlier_filed)
    load(
        persistence,
        apple_facts(
            Revenues=concept("Revenues", "USD", []),
            SalesRevenueNet=concept("Sales", "USD", []),
            RevenueFromContractWithCustomerExcludingAssessedTax=concept("Fees", "USD", [fees]),
            InterestIncomeExpenseNet=concept("Net interest income", "USD", interest),
        ),
    )

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert figures(result) == []
    assert [m.reason for m in financials(result).missing] == ["metric_not_reported"]


async def test_keeps_a_stray_fact_of_another_concept_from_replacing_the_latest_year(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_KS["2026-09-26"]
    stray = fact("2026-09-26", 0, accession, start="2025-09-28", filed=filed)
    load(persistence, apple_facts(Revenues=concept("Revenues", "USD", [stray])))

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert [value for _, _, value, _ in figures(result)] == [
        478_834_000_000,
        416_161_000_000,
        391_035_000_000,
    ]


async def test_counts_a_year_that_only_later_filings_report(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "metrics": ["revenue"], "periods": 5}
    )

    assert figures(result)[4] == (
        "revenue",
        "2022-09-24",
        394_328_000_000,
        "0000320193-24-000123",
    )


async def test_gives_a_year_in_the_currency_the_company_then_reported_in(
    call_tool: CallTool, persistence: Persistence
) -> None:
    in_dollars = annual(
        {"2025-09-27": 416_161_000_000, "2026-09-26": 478_834_000_000},
        reported_in=["2025-09-27", "2026-09-26"],
    )
    in_pounds = annual({"2024-09-28": 308_000_000_000}, reported_in=["2024-09-28"])
    load(
        persistence,
        apple_facts(
            RevenueFromContractWithCustomerExcludingAssessedTax={
                "label": "Revenue",
                "units": {"USD": in_dollars, "GBP": in_pounds},
            }
        ),
    )

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    answer = financials(result)
    assert [(v.period_end.isoformat(), v.unit) for v in answer.values] == [
        ("2026-09-26", "USD"),
        ("2025-09-27", "USD"),
        ("2024-09-28", "GBP"),
    ]
    assert (
        "Apple Inc. revenue is in USD for the periods ending 2025-09-27, 2026-09-26; GBP for the "
        "periods ending 2024-09-28: convert before comparing them."
    ) in answer.notes


async def test_says_find_metrics_has_nothing_before_the_first_load(
    call_tool: CallTool, loaded: FakeCompanyFactsStore
) -> None:
    loaded.load = CompanyFactsLoad()

    result = await call_tool("find_metrics", {"company": "AAPL"})

    assert result["reason"] == "not_loaded"


def with_fees_and(persistence: Persistence, fees: float, **reported: float) -> None:
    """Apple's facts with only `fees` and each of `reported` for revenue's year, 2026."""
    accession, filed = TEN_KS["2026-09-26"]

    def latest(value: float) -> list[dict[str, object]]:
        return [fact("2026-09-26", value, accession, start="2025-09-28", filed=filed)]

    load(
        persistence,
        apple_facts(
            Revenues=concept("Revenues", "USD", []),
            SalesRevenueNet=concept("Sales", "USD", []),
            RevenueFromContractWithCustomerExcludingAssessedTax=concept(
                "Contract revenue", "USD", latest(fees)
            ),
            **{name: concept(name, "USD", latest(value)) for name, value in reported.items()},
        ),
    )


async def test_answers_no_revenue_for_a_bank_whose_fees_exceed_its_interest_income(
    call_tool: CallTool, persistence: Persistence
) -> None:
    with_fees_and(
        persistence,
        546_000_000,
        InterestAndDividendIncomeOperating=413_000_000,
        NoninterestIncome=133_000_000,
    )

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert figures(result) == []
    assert [m.reason for m in financials(result).missing] == ["metric_not_reported"]


async def test_answers_no_revenue_for_a_credit_fund_whose_income_is_interest(
    call_tool: CallTool, persistence: Persistence
) -> None:
    with_fees_and(persistence, 400_000, InterestAndDividendIncomeOperating=73_000_000)

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert figures(result) == []
    assert [m.reason for m in financials(result).missing] == ["metric_not_reported"]


async def test_keeps_the_revenue_of_a_company_with_large_interest_on_its_cash(
    call_tool: CallTool, persistence: Persistence
) -> None:
    with_fees_and(persistence, 8_000_000, InterestAndDividendIncomeOperating=4_200_000)

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert [(end, value) for _, end, value, _ in figures(result)] == [("2026-09-26", 8_000_000)]


async def test_answers_no_revenue_for_a_bank_whose_contract_revenue_is_zero(
    call_tool: CallTool, persistence: Persistence
) -> None:
    with_fees_and(persistence, 0, InterestIncomeExpenseNet=36_000_000, NoninterestIncome=9_000_000)

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert figures(result) == []


async def test_tells_a_bank_from_a_stray_fee_figure_when_one_period_is_asked_for(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_KS["2026-09-26"]
    stray_fees = fact("2026-09-26", 10_000_000, accession, start="2025-09-28", filed=filed)
    interest = fact("2026-09-26", 100_000_000, accession, start="2025-09-28", filed=filed)
    with_tax = annual(
        {"2024-09-28": 900_000_000, "2025-09-27": 950_000_000, "2026-09-26": 1_000_000_000},
        reported_in=["2024-09-28", "2025-09-27", "2026-09-26"],
    )
    load(
        persistence,
        apple_facts(
            Revenues=concept("Revenues", "USD", []),
            SalesRevenueNet=concept("Sales", "USD", []),
            RevenueFromContractWithCustomerExcludingAssessedTax=concept(
                "Contract revenue", "USD", [stray_fees]
            ),
            RevenueFromContractWithCustomerIncludingAssessedTax=concept(
                "Contract revenue with tax", "USD", with_tax
            ),
            InterestIncomeExpenseNet=concept("Net interest income", "USD", [interest]),
        ),
    )

    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "metrics": ["revenue"], "periods": 1}
    )

    assert [value for _, _, value, _ in figures(result)] == [1_000_000_000]


async def test_keeps_a_zero_revenue_when_interest_income_is_zero_too(
    call_tool: CallTool, persistence: Persistence
) -> None:
    with_fees_and(persistence, 0, InterestIncomeExpenseNet=0)

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert [(end, value) for _, end, value, _ in figures(result)] == [("2026-09-26", 0)]


async def test_compares_interest_with_contract_revenue_only_in_the_same_currency(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_KS["2026-09-26"]
    fees = fact("2026-09-26", 5_000_000, accession, start="2025-09-28", filed=filed)
    interest = fact("2026-09-26", 600_000_000, accession, start="2025-09-28", filed=filed)
    load(
        persistence,
        apple_facts(
            Revenues=concept("Revenues", "USD", []),
            SalesRevenueNet=concept("Sales", "USD", []),
            RevenueFromContractWithCustomerExcludingAssessedTax=concept(
                "Contract revenue", "USD", [fees]
            ),
            InterestIncomeExpenseNet=concept("Net interest income", "JPY", [interest]),
        ),
    )

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert [(end, value) for _, end, value, _ in figures(result)] == [("2026-09-26", 5_000_000)]
