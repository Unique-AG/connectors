from datetime import date
from datetime import datetime
from datetime import UTC

from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import FindMetricsResult
from edgar_mcp.contexts import GetFinancialsResult
from edgar_mcp.contexts.financials.derived import _differs_as_of
from edgar_mcp.contexts.financials.derived import _disagrees
from edgar_mcp.contexts.financials.facts_json import CompanyFactsJson
from edgar_mcp.contexts.financials.facts_json import Fact
from edgar_mcp.contexts.financials.get_financials import _splits
from edgar_mcp.contexts.financials.periods import Reported
from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import Persistence
from tests.conftest import CallTool
from tests.fake_facts import annual
from tests.fake_facts import apple_facts
from tests.fake_facts import company_facts
from tests.fake_facts import concept
from tests.fake_facts import contract_revenue_rows
from tests.fake_facts import EMPTY_FACTS
from tests.fake_facts import entry
from tests.fake_facts import fact
from tests.fake_facts import LATER_TEN_KS
from tests.fake_facts import quarter
from tests.fake_facts import REVENUE
from tests.fake_facts import Row
from tests.fake_facts import TEN_KS
from tests.fake_facts import TEN_QS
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


def derivations(result: dict[str, object]) -> list[tuple[str, float, str | None]]:
    return [
        (value.period_end.isoformat(), value.value, value.derivation)
        for value in financials(result).values
    ]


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


async def test_gives_quarters_with_the_fourth_derived_from_the_fiscal_year(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "quarterly", "periods": 4},
    )

    assert derivations(result) == [
        (
            "2026-09-26",
            114_477_000_000,
            "fiscal year to 2026-09-26 − 9 months to 2026-06-27 from 0000320193-26-000020",
        ),
        ("2026-06-27", 109_417_000_000, None),
        ("2026-03-28", 111_184_000_000, None),
        ("2025-12-27", 143_756_000_000, None),
    ]
    fourth = financials(result).values[0]
    assert (fourth.period_start.isoformat() if fourth.period_start else None) == "2026-06-28"
    assert fourth.accession == "0000320193-26-000026"
    assert fourth.title == "Apple Inc. revenue, 2026-06-28 to 2026-09-26 (derived)"
    assert any("marked `derived`" in note for note in financials(result).notes)


async def test_derives_quarterly_cash_flows_from_the_year_to_date_figures(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_financials",
        {
            "companies": ["AAPL"],
            "metrics": ["operating_cash_flow"],
            "period_type": "quarterly",
            "periods": 4,
        },
    )

    assert derivations(result) == [
        (
            "2026-09-26",
            28_101_000_000,
            "fiscal year to 2026-09-26 − 9 months to 2026-06-27 from 0000320193-26-000020",
        ),
        (
            "2026-06-27",
            34_369_000_000,
            "9 months to 2026-06-27 − 6 months to 2026-03-28 from 0000320193-26-000013",
        ),
        (
            "2026-03-28",
            28_702_000_000,
            "6 months to 2026-03-28 − 3 months to 2025-12-27 from 0000320193-26-000006",
        ),
        ("2025-12-27", 53_925_000_000, None),
    ]


async def test_subtracts_only_a_10_q_s_year_to_date_figure_from_the_next_10_q_s(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, _ = TEN_QS["2026-03-28"]
    eight_k = fact(
        "2026-03-28",
        82_627_000_000,
        "0000320193-26-000015",
        start="2025-09-28",
        form="8-K",
        filed="2026-06-15",
    )
    cash_flows = [
        quarter("2025-12-27", 53_925_000_000, start="2025-09-28"),
        quarter("2026-03-28", 82_627_000_000, start="2025-09-28"),
        eight_k,
        quarter("2026-06-27", 116_996_000_000, start="2025-09-28"),
    ]
    load(
        persistence,
        apple_facts(
            NetCashProvidedByUsedInOperatingActivities=concept(
                "Operating cash flow", "USD", cash_flows
            )
        ),
    )

    result = await call_tool(
        "get_financials",
        {
            "companies": ["AAPL"],
            "metrics": ["operating_cash_flow"],
            "period_type": "quarterly",
            "periods": 3,
        },
    )

    assert derivations(result)[0] == (
        "2026-06-27",
        34_369_000_000,
        f"9 months to 2026-06-27 − 6 months to 2026-03-28 from {accession}",
    )


async def test_gives_the_trailing_twelve_months_as_four_quarters_or_the_fiscal_year(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "ttm", "periods": 2},
    )

    assert derivations(result) == [
        ("2026-09-26", 478_834_000_000, None),
        (
            "2026-06-27",
            466_823_000_000,
            "sum of the 4 quarters ending 2025-09-27, 2025-12-27, 2026-03-28, 2026-06-27, from "
            "the filings 0000320193-25-000073, 0000320193-26-000006, 0000320193-26-000013, "
            "0000320193-26-000020, 0000320193-26-000026",
        ),
    ]
    trailing = financials(result).values[1]
    assert (trailing.period_start.isoformat() if trailing.period_start else None) == "2025-06-29"


async def test_sums_a_trailing_twelve_months_across_a_change_of_concept(
    call_tool: CallTool, persistence: Persistence
) -> None:
    moved = {"2026-03-28", "2026-06-27"}
    rows = contract_revenue_rows()
    load(
        persistence,
        apple_facts(
            RevenueFromContractWithCustomerExcludingAssessedTax=concept(
                "Revenue from Contract with Customer",
                "USD",
                [row for row in rows if row["end"] not in moved],
            ),
            Revenues=concept(
                "Revenues",
                "USD",
                annual(REVENUE, reported_in=["2018-09-29"])
                + [row for row in rows if row["end"] in moved],
            ),
        ),
    )

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "ttm", "periods": 2},
    )

    trailing = financials(result).values[1]
    assert (trailing.period_end.isoformat(), trailing.value) == ("2026-06-27", 466_823_000_000)
    assert trailing.derivation is not None
    assert trailing.derivation.endswith(
        "reported as us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax then "
        "us-gaap:Revenues"
    )


async def test_leaves_out_a_trailing_twelve_months_whose_quarters_a_later_year_to_date_restated(
    call_tool: CallTool, persistence: Persistence
) -> None:
    nine_months_restated = fact(
        "2026-06-27",
        350_000_000_000,
        "0000320193-26-000025",
        start="2025-09-28",
        form="10-Q/A",
        filed="2026-08-15",
    )
    with_revenue_rows(persistence, [*contract_revenue_rows(), nine_months_restated])

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "ttm", "periods": 2},
    )

    assert [v.period_end.isoformat() for v in financials(result).values] == ["2026-09-26"]
    assert [m.message.split(" is left out")[0] for m in financials(result).missing] == [
        "Apple Inc. revenue for the trailing twelve months ending 2026-06-27"
    ]


async def test_sums_a_trailing_twelve_months_whose_quarters_miss_the_year_to_date_by_rounding(
    call_tool: CallTool, persistence: Persistence
) -> None:
    # A thousandth of Apple's revenue, presented in millions: the nine months to 2026-06-27 are
    # 366 where the quarters, each rounded, add up to 364.
    in_millions = [
        {**row, "val": round(float(str(row["val"])) / 1e9) * 1_000_000}
        for row in contract_revenue_rows()
    ]
    rounded = [
        {**row, "val": 366_000_000}
        if row["end"] == "2026-06-27" and row.get("start") == "2025-09-28"
        else row
        for row in in_millions
    ]
    with_revenue_rows(persistence, rounded)

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "ttm", "periods": 2},
    )

    assert [v.period_end.isoformat() for v in financials(result).values] == [
        "2026-09-26",
        "2026-06-27",
    ]
    assert financials(result).missing == []


async def test_leaves_out_a_ttm_across_a_concept_change_that_the_earlier_concept_restated(
    call_tool: CallTool, persistence: Persistence
) -> None:
    moved = {"2026-03-28", "2026-06-27"}
    rows = contract_revenue_rows()
    nine_months = [
        row for row in rows if row["end"] == "2026-06-27" and row["start"] == "2025-09-28"
    ]
    restated = {**nine_months[0], "val": 350_000_000_000, "accn": "0000320193-26-000025"}
    load(
        persistence,
        apple_facts(
            RevenueFromContractWithCustomerExcludingAssessedTax=concept(
                "Revenue from Contract with Customer",
                "USD",
                [row for row in rows if row["end"] not in moved] + [restated],
            ),
            Revenues=concept(
                "Revenues",
                "USD",
                annual(REVENUE, reported_in=["2018-09-29"])
                + [row for row in rows if row["end"] in moved and row not in nine_months],
            ),
        ),
    )

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "ttm", "periods": 2},
    )

    assert [v.period_end.isoformat() for v in financials(result).values] == ["2026-09-26"]


def test_allows_each_figure_its_own_rounding_when_presented_at_different_scales() -> None:
    def quarter_fact(start: str, end: str, val: float) -> Reported:
        return Reported(
            concept="us-gaap:Revenues",
            label="Revenues",
            unit="USD",
            fact=Fact(
                start=date.fromisoformat(start),
                end=date.fromisoformat(end),
                val=val,
                accn="0001000001-26-000010",
                form="10-Q",
                filed=date(2026, 8, 1),
            ),
            reporters=1,
        )

    six_months = quarter_fact("2026-01-01", "2026-06-30", 101_000).fact
    four = [
        quarter_fact("2026-04-01", "2026-06-30", -999_000),
        quarter_fact("2026-01-01", "2026-03-31", 1_000_000),
        quarter_fact("2025-10-01", "2025-12-31", 500_000),
        quarter_fact("2025-07-01", "2025-09-30", 500_000),
    ]

    assert not _disagrees(six_months, four=four)


async def test_gives_a_balance_as_at_the_end_of_the_trailing_twelve_months(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["total_assets"], "period_type": "ttm", "periods": 2},
    )

    assert derivations(result) == [
        ("2026-09-26", 404_548_000_000, None),
        ("2026-06-27", 380_000_000_000, None),
    ]


async def test_gives_a_statement_as_its_fixed_metrics(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "statement": "cash_flow", "periods": 1}
    )

    assert figures(result) == [
        ("operating_cash_flow", "2026-09-26", 145_097_000_000, "0000320193-26-000026")
    ]
    missing = financials(result).missing
    assert {m.metric for m in missing} == {
        "d_and_a",
        "stock_compensation",
        "capex",
        "investing_cash_flow",
        "dividends_paid",
        "buybacks",
        "financing_cash_flow",
    }
    assert any("cash flow statement is approximated" in n for n in financials(result).notes)


@pytest.mark.parametrize(
    "arguments", [{}, {"metrics": ["revenue"], "statement": "income"}], ids=["neither", "both"]
)
async def test_refuses_anything_but_metrics_or_a_statement(
    call_tool: CallTool, arguments: dict[str, object]
) -> None:
    with pytest.raises(ToolError, match="either `metrics` or `statement`"):
        await call_tool("get_financials", {"companies": ["AAPL"], **arguments})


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
            "Apple Inc. reported no us-gaap:Revenues for the fiscal years ending "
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
    assert [alias.alias for alias in metrics.aliases] == ["revenue", "cost_of_revenue"]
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
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "quarterly", "periods": 3},
    )

    assert [end for _, end, _, _ in figures(result)] == ["2026-09-26", "2026-06-27", "2026-05-23"]


async def test_notes_a_jump_in_shares_outstanding_among_the_filings_of_per_share_figures(
    call_tool: CallTool, persistence: Persistence
) -> None:
    covers = [
        ("2026-01-16", 14_800_000_000, "2025-12-27"),
        ("2026-04-17", 59_200_000_000, "2026-03-28"),
        ("2026-07-18", 59_100_000_000, "2026-06-27"),
    ]
    load(
        persistence,
        apple_facts(
            [fact("2025-10-17", 14_840_000_000, TEN_KS["2025-09-27"][0], filed="2025-10-31")]
            + [
                fact(day, shares, TEN_QS[end][0], form="10-Q", filed=TEN_QS[end][1])
                for day, shares, end in covers
            ],
            EarningsPerShareDiluted=concept(
                "Earnings Per Share, Diluted",
                "USD/shares",
                [
                    quarter("2025-12-27", 9.64, start="2025-09-28"),
                    quarter("2026-03-28", 1.84, start="2025-12-28"),
                    quarter("2026-06-27", 1.79, start="2026-03-29"),
                ],
            ),
        ),
    )

    quarterly = await call_tool(
        "get_financials",
        {
            "companies": ["AAPL"],
            "metrics": ["eps_diluted"],
            "period_type": "quarterly",
            "periods": 4,
        },
    )
    annual = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert (
        "Apple Inc. eps_diluted: its shares outstanding went from 14,800,000,000 on 2026-01-16 "
        "to 59,200,000,000 on 2026-04-17, 4 times as many: a stock split, reverse split or "
        "large share issuance. If it was a split, those of these figures filed before it are not "
        "adjusted for it."
    ) in financials(quarterly).notes
    assert not any("stock split" in note for note in financials(annual).notes)


def test_takes_a_cover_page_s_corrected_share_count_and_when_it_was_first_filed() -> None:
    def covers(*rows: tuple[str, float, str]) -> CompanyFactsJson:
        return CompanyFactsJson.model_validate(
            apple_facts(
                [
                    fact(day, shares, f"0000320193-26-00000{number}", form="10-Q", filed=filed)
                    for number, (day, shares, filed) in enumerate(rows)
                ]
            )
        )

    corrected = covers(
        ("2026-01-16", 14_800_000_000, "2026-01-30"),
        ("2026-01-16", 59_200_000_000, "2026-03-02"),
        ("2026-04-17", 59_200_000_000, "2026-05-01"),
    )
    jump = covers(
        ("2026-01-16", 14_000_000_000, "2026-01-30"),
        ("2026-01-16", 14_800_000_000, "2026-03-02"),
        ("2026-04-17", 59_200_000_000, "2026-05-01"),
    )

    assert _splits(corrected) == []
    [split] = _splits(jump)
    assert (split.before.shares, split.before.filed.isoformat()) == (14_800_000_000, "2026-01-30")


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


async def test_takes_revenue_from_a_later_concept_when_the_first_holds_a_part(
    call_tool: CallTool, persistence: Persistence
) -> None:
    segment = annual(
        {"2024-09-28": 9_100_000_000, "2025-09-27": 10_500_000_000, "2026-09-26": 11_200_000_000},
        reported_in=LATER_TEN_KS,
    )
    load(persistence, apple_facts(Revenues=concept("Revenues", "USD", segment)))

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert [(value.value, value.concept) for value in financials(result).values] == [
        (478_834_000_000, "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"),
        (416_161_000_000, "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"),
        (391_035_000_000, "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"),
    ]


async def test_keeps_the_first_revenue_when_a_later_one_is_it_a_thousand_times_over(
    call_tool: CallTool, persistence: Persistence
) -> None:
    thousandths = annual(
        {end: value / 1_000 for end, value in REVENUE.items() if end >= "2024"},
        reported_in=LATER_TEN_KS,
    )
    load(persistence, apple_facts(Revenues=concept("Revenues", "USD", thousandths)))

    result = await call_tool("get_financials", {"companies": ["AAPL"], "metrics": ["revenue"]})

    assert [(value.value, value.concept) for value in financials(result).values] == [
        (478_834_000, "us-gaap:Revenues"),
        (416_161_000, "us-gaap:Revenues"),
        (391_035_000, "us-gaap:Revenues"),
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


async def test_counts_a_statement_as_its_metrics_toward_the_150_figures(
    call_tool: CallTool,
) -> None:
    with pytest.raises(ToolError, match="up to 156 figures"):
        await call_tool(
            "get_financials", {"companies": ["AAPL"], "statement": "income", "periods": 13}
        )


async def test_judges_a_bank_by_the_fiscal_year_of_a_derived_fourth_quarter(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_KS["2026-09-26"]
    fees = [
        fact("2026-09-26", 1_660_000_000, accession, start="2025-09-28", filed=filed),
        quarter("2026-06-27", 1_250_000_000, start="2025-09-28"),
    ]
    interest = fact("2026-09-26", 6_950_000_000, accession, start="2025-09-28", filed=filed)
    load(
        persistence,
        apple_facts(
            Revenues=concept("Revenues", "USD", []),
            SalesRevenueNet=concept("Sales", "USD", []),
            RevenueFromContractWithCustomerExcludingAssessedTax=concept("Fees", "USD", fees),
            InterestIncomeExpenseNet=concept("Net interest income", "USD", [interest]),
        ),
    )

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "quarterly", "periods": 1},
    )

    assert figures(result) == []
    assert [m.reason for m in financials(result).missing] == ["metric_not_reported"]


def with_revenue_rows(persistence: Persistence, rows: list[dict[str, object]]) -> None:
    load(
        persistence,
        apple_facts(
            RevenueFromContractWithCustomerExcludingAssessedTax=concept("Revenue", "USD", rows)
        ),
    )


async def test_keeps_a_flows_mistagged_instant_from_answering_a_fourth_quarter(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_KS["2026-09-26"]
    year_as_instant = fact("2026-09-26", 478_834_000_000, accession, filed=filed)
    with_revenue_rows(persistence, [*contract_revenue_rows(), year_as_instant])

    quarterly = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "quarterly", "periods": 1},
    )
    ttm = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "ttm", "periods": 20},
    )

    assert [(v.period_start, v.value) for v in financials(quarterly).values] == [
        (date(2026, 6, 28), 114_477_000_000)
    ]
    assert [v.value for v in financials(ttm).values][:2] == [478_834_000_000, 466_823_000_000]


async def test_keeps_a_flows_mistagged_instant_from_answering_a_10_q_quarter(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_QS["2026-06-27"]
    repeated_as_instant = fact("2026-03-28", 254_940_000_000, accession, form="10-Q", filed=filed)
    with_revenue_rows(persistence, [*contract_revenue_rows(), repeated_as_instant])

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "ttm", "periods": 2},
    )

    assert [v.value for v in financials(result).values] == [478_834_000_000, 466_823_000_000]


async def test_sums_no_trailing_twelve_months_from_quarters_that_overlap(
    call_tool: CallTool, persistence: Persistence
) -> None:
    rows = [
        quarter("2026-03-28", 111_184_000_000, start="2025-12-01")
        if row["end"] == "2026-03-28" and row.get("start") == "2025-12-28"
        else row
        for row in contract_revenue_rows()
    ]
    with_revenue_rows(persistence, rows)

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "ttm", "periods": 2},
    )

    assert [v.period_end.isoformat() for v in financials(result).values] == ["2026-09-26"]
    assert [(m.reason, m.message) for m in financials(result).missing] == [
        (
            "no_data_for_periods",
            "Apple Inc. reported no revenue for the trailing twelve months ending 2026-06-27.",
        )
    ]


async def test_sums_no_trailing_twelve_months_from_quarters_that_leave_days_uncovered(
    call_tool: CallTool, persistence: Persistence
) -> None:
    rows = [
        quarter("2026-03-28", 111_184_000_000, start="2026-01-02")
        if row["end"] == "2026-03-28" and row.get("start") == "2025-12-28"
        else row
        for row in contract_revenue_rows()
    ]
    with_revenue_rows(persistence, rows)

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "ttm", "periods": 2},
    )

    assert [v.period_end.isoformat() for v in financials(result).values] == ["2026-09-26"]
    assert [m.reason for m in financials(result).missing] == ["no_data_for_periods"]


def eps_and_missing(result: dict[str, object]) -> tuple[list[tuple[str, float]], list[str]]:
    answer = financials(result)
    return (
        [(value.period_end.isoformat(), value.value) for value in answer.values],
        [f"{missing.reason}: {missing.message}" for missing in answer.missing],
    )


WALMART = 104169
WALMART_EPS: list[Row] = [
    ("2022-02-01", "2022-04-30", 0.74, "10-Q", "2022-06-03", "0000104169-22-000029"),
    ("2022-02-01", "2022-07-31", 2.61, "10-Q", "2022-09-02", "0000104169-22-000072"),
    ("2022-05-01", "2022-07-31", 1.88, "10-Q", "2022-09-02", "0000104169-22-000072"),
    ("2022-02-01", "2022-10-31", 1.97, "10-Q", "2022-12-01", "0000104169-22-000083"),
    ("2022-08-01", "2022-10-31", -0.66, "10-Q", "2022-12-01", "0000104169-22-000083"),
    ("2022-02-01", "2022-10-31", 1.97, "10-Q", "2023-11-30", "0000104169-23-000132"),
    ("2022-08-01", "2022-10-31", -0.66, "10-Q", "2023-11-30", "0000104169-23-000132"),
    ("2022-02-01", "2023-01-31", 4.27, "10-K", "2023-03-17", "0000104169-23-000020"),
    # Restated for the 3-for-1 split of February 2024; the nine months never were.
    ("2022-02-01", "2023-01-31", 1.42, "10-K", "2024-03-15", "0000104169-24-000056"),
    ("2022-02-01", "2023-01-31", 1.42, "10-K", "2025-03-14", "0000104169-25-000021"),
]


async def test_leaves_out_a_fourth_quarter_whose_year_a_later_10_k_restated_for_a_split(
    call_tool: CallTool, loaded: FakeCompanyFactsStore
) -> None:
    loaded.entries[WALMART] = entry(WALMART, company_facts("Walmart Inc.", eps_diluted=WALMART_EPS))

    result = await call_tool(
        "get_financials",
        {
            "companies": [str(WALMART)],
            "metrics": ["eps_diluted"],
            "period_type": "quarterly",
            "periods": 4,
        },
    )

    assert eps_and_missing(result) == (
        [("2022-10-31", -0.66), ("2022-07-31", 1.88), ("2022-04-30", 0.74)],
        [
            "not_derived: Walmart Inc. eps_diluted for the fiscal quarters ending 2023-01-31 is "
            "left out: a later filing restated one of the figures it is computed from and not "
            "the other, as after a sale of a business or a stock split, so they cover different "
            "things. `annual` gives each fiscal year as last reported."
        ],
    )


BOOKING = 1075531
BOOKING_EPS: list[Row] = [
    ("2025-01-01", "2025-03-31", 10.07, "10-Q", "2025-04-29", "0001075531-25-000024"),
    ("2025-01-01", "2025-06-30", 37.38, "10-Q", "2025-07-29", "0001075531-25-000036"),
    ("2025-04-01", "2025-06-30", 27.43, "10-Q", "2025-07-29", "0001075531-25-000036"),
    ("2025-01-01", "2025-09-30", 121.39, "10-Q", "2025-10-28", "0001075531-25-000051"),
    ("2025-07-01", "2025-09-30", 84.41, "10-Q", "2025-10-28", "0001075531-25-000051"),
    ("2025-01-01", "2025-12-31", 165.57, "10-K", "2026-02-18", "0001075531-26-000009"),
    # After the 25-for-1 split of April 2026 each 10-Q restates the year before's quarters.
    ("2025-01-01", "2025-03-31", 0.4, "10-Q", "2026-04-28", "0001075531-26-000025"),
    ("2026-01-01", "2026-03-31", 1.36, "10-Q", "2026-04-28", "0001075531-26-000025"),
    ("2025-01-01", "2025-06-30", 1.5, "10-Q", "2026-08-04", "0001075531-26-000037"),
    ("2025-04-01", "2025-06-30", 1.1, "10-Q", "2026-08-04", "0001075531-26-000037"),
    ("2026-01-01", "2026-06-30", 3.88, "10-Q", "2026-08-04", "0001075531-26-000037"),
    ("2026-04-01", "2026-06-30", 2.53, "10-Q", "2026-08-04", "0001075531-26-000037"),
    ("2025-01-01", "2025-09-30", 4.86, "10-Q", "2026-11-03", "0001075531-26-000045"),
    ("2025-07-01", "2025-09-30", 3.38, "10-Q", "2026-11-03", "0001075531-26-000045"),
    ("2026-01-01", "2026-09-30", 7.45, "10-Q", "2026-11-03", "0001075531-26-000045"),
    ("2026-07-01", "2026-09-30", 3.61, "10-Q", "2026-11-03", "0001075531-26-000045"),
]


async def test_leaves_out_a_fourth_quarter_whose_nine_months_were_restated_for_a_split(
    call_tool: CallTool, loaded: FakeCompanyFactsStore
) -> None:
    facts = company_facts("Booking Holdings Inc.", eps_diluted=BOOKING_EPS)
    loaded.entries[BOOKING] = entry(BOOKING, facts)

    quarterly = await call_tool(
        "get_financials",
        {
            "companies": [str(BOOKING)],
            "metrics": ["eps_diluted"],
            "period_type": "quarterly",
            "periods": 4,
        },
    )
    ttm = await call_tool(
        "get_financials",
        {
            "companies": [str(BOOKING)],
            "metrics": ["eps_diluted"],
            "period_type": "ttm",
            "periods": 1,
        },
    )

    values, missing = eps_and_missing(quarterly)
    assert values == [("2026-09-30", 3.61), ("2026-06-30", 2.53), ("2026-03-31", 1.36)]
    assert [m.split(" is left out")[0] for m in missing] == [
        "not_derived: Booking Holdings Inc. eps_diluted for the fiscal quarters ending 2025-12-31"
    ]
    values, missing = eps_and_missing(ttm)
    assert values == []
    assert [m.split(" is left out")[0] for m in missing] == [
        "not_derived: Booking Holdings Inc. eps_diluted for the trailing twelve months ending "
        "2026-09-30"
    ]


NVIDIA = 1045810
NVIDIA_EPS: list[Row] = [
    ("2022-01-31", "2022-10-30", 1.17, "10-Q", "2022-11-18", "0001045810-22-000166"),
    ("2022-08-01", "2022-10-30", 0.27, "10-Q", "2022-11-18", "0001045810-22-000166"),
    ("2022-01-31", "2023-01-29", 1.74, "10-K", "2023-02-24", "0001045810-23-000017"),
    ("2023-01-30", "2023-04-30", 0.82, "10-Q", "2023-05-26", "0001045810-23-000093"),
    ("2023-01-30", "2023-07-30", 3.3, "10-Q", "2023-08-28", "0001045810-23-000175"),
    ("2023-05-01", "2023-07-30", 2.48, "10-Q", "2023-08-28", "0001045810-23-000175"),
    ("2022-01-31", "2022-10-30", 1.17, "10-Q", "2023-11-21", "0001045810-23-000227"),
    ("2022-08-01", "2022-10-30", 0.27, "10-Q", "2023-11-21", "0001045810-23-000227"),
    ("2022-01-31", "2023-01-29", 1.74, "10-K", "2024-02-21", "0001045810-24-000029"),
    ("2023-01-30", "2023-04-30", 0.82, "10-Q", "2024-05-29", "0001045810-24-000124"),
    # After the 10-for-1 split of June 2024.
    ("2023-01-30", "2023-07-30", 0.33, "10-Q", "2024-08-28", "0001045810-24-000264"),
    ("2023-05-01", "2023-07-30", 0.25, "10-Q", "2024-08-28", "0001045810-24-000264"),
]
NVIDIA_COVERS: list[Row] = [
    ("", "2024-05-24", 2_460_000_000, "10-Q", "2024-05-29", "0001045810-24-000124"),
    ("", "2024-08-23", 24_530_000_000, "10-Q", "2024-08-28", "0001045810-24-000264"),
]
NVIDIA_YEAR_RESTATED: Row = (
    "2022-01-31",
    "2023-01-29",
    0.17,
    "10-K",
    "2025-02-26",
    "0001045810-25-000023",
)


@pytest.mark.parametrize(
    ("restated_year", "why"),
    [
        ([NVIDIA_YEAR_RESTATED], "a later filing restated one of the figures"),
        ([], "its shares outstanding went from 2,460,000,000 on 2024-05-24 to 24,530,000,000"),
    ],
    ids=["with the year restated", "with quarters filed on both sides of the split"],
)
async def test_leaves_out_a_trailing_twelve_months_of_quarters_on_both_sides_of_a_split(
    *, call_tool: CallTool, loaded: FakeCompanyFactsStore, restated_year: list[Row], why: str
) -> None:
    facts = company_facts(
        "NVIDIA CORP", eps_diluted=NVIDIA_EPS + restated_year, covers=NVIDIA_COVERS
    )
    loaded.entries[NVIDIA] = entry(NVIDIA, facts)

    result = await call_tool(
        "get_financials",
        {
            "companies": [str(NVIDIA)],
            "metrics": ["eps_diluted"],
            "period_type": "ttm",
            "periods": 1,
        },
    )

    values, missing = eps_and_missing(result)
    assert values == []
    assert len(missing) == 1
    assert missing[0].startswith(
        "not_derived: NVIDIA CORP eps_diluted for the trailing twelve months ending 2023-07-30 is "
        f"left out: {why}"
    )


async def test_says_a_share_count_is_not_derived_for_a_fourth_quarter_or_a_ttm(
    call_tool: CallTool, persistence: Persistence
) -> None:
    accession, filed = TEN_KS["2026-09-26"]
    counts = [
        fact("2026-09-26", 15_004_697_000, accession, start="2025-09-28", filed=filed),
        quarter("2026-06-27", 14_948_500_000, start="2026-03-29"),
        quarter("2026-03-28", 14_994_082_000, start="2025-12-28"),
        quarter("2025-12-27", 15_150_865_000, start="2025-09-28"),
    ]
    load(
        persistence,
        apple_facts(
            WeightedAverageNumberOfDilutedSharesOutstanding=concept(
                "Weighted average diluted shares", "shares", counts
            )
        ),
    )

    quarterly = await call_tool(
        "get_financials",
        {
            "companies": ["AAPL"],
            "metrics": ["shares_diluted"],
            "period_type": "quarterly",
            "periods": 2,
        },
    )
    ttm = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["shares_diluted"], "period_type": "ttm", "periods": 2},
    )

    assert eps_and_missing(quarterly) == (
        [("2026-06-27", 14_948_500_000)],
        [
            "not_derived: No filing reports Apple Inc.'s shares_diluted for the fiscal quarters "
            "ending 2026-09-26, and a share count or ratio is not derived from other periods, as "
            "it doesn't add up. `annual` gives the fiscal year's."
        ],
    )
    assert eps_and_missing(ttm) == (
        [("2026-09-26", 15_004_697_000)],
        [
            "not_derived: No filing reports Apple Inc.'s shares_diluted for the trailing twelve "
            "months ending 2026-06-27, and a share count or ratio is not derived from other "
            "periods, as it doesn't add up. `annual` gives each fiscal year's, and `quarterly` "
            "each 10-Q quarter's."
        ],
    )


async def test_derives_a_fourth_quarter_in_the_currency_its_parts_were_reported_in(
    call_tool: CallTool, persistence: Persistence
) -> None:
    year_2025, filed_2025 = TEN_KS["2025-09-27"]
    nine_months, filed_nine_months = TEN_QS["2025-06-28"]
    in_pounds = [
        fact("2025-09-27", 300_000_000_000, year_2025, start="2024-09-29", filed=filed_2025),
        fact(
            "2025-06-28",
            225_000_000_000,
            nine_months,
            start="2024-09-29",
            form="10-Q",
            filed=filed_nine_months,
        ),
        fact(
            "2025-06-28",
            70_000_000_000,
            nine_months,
            start="2025-03-30",
            form="10-Q",
            filed=filed_nine_months,
        ),
    ]
    in_dollars = [
        row
        for row in contract_revenue_rows()
        if row["end"] != "2025-06-28" and (row["end"], row["accn"]) != ("2025-09-27", year_2025)
    ]
    load(
        persistence,
        apple_facts(
            RevenueFromContractWithCustomerExcludingAssessedTax={
                "label": "Revenue",
                "units": {"USD": in_dollars, "GBP": in_pounds},
            }
        ),
    )

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["revenue"], "period_type": "quarterly", "periods": 5},
    )

    old_fourth = next(
        value for value in financials(result).values if value.period_end == date(2025, 9, 27)
    )
    assert (old_fourth.value, old_fourth.unit) == (75_000_000_000, "GBP")
    assert old_fourth.derivation == (
        f"fiscal year to 2025-09-27 − 9 months to 2025-06-28 from {nine_months}"
    )


def test_counts_a_nine_months_restated_a_few_days_off_its_start_as_restated() -> None:
    original = Fact(
        start=date(2025, 9, 28),
        end=date(2026, 6, 27),
        val=364_357_000_000,
        accn="0000320193-26-000020",
        form="10-Q",
        filed=date(2026, 7, 31),
    )
    restated = original.model_copy(
        update={"start": date(2025, 9, 29), "val": 350_000_000_000, "filed": date(2027, 7, 30)}
    )

    assert _differs_as_of(
        [original, restated], latest=restated, day=date(2026, 11, 3), start=date(2025, 9, 28)
    )


def test_counts_nine_months_tagged_on_either_side_of_the_year_start_as_one_period() -> None:
    original = Fact(
        start=date(2025, 12, 28),
        end=date(2026, 9, 30),
        val=900,
        accn="0001000001-26-000030",
        form="10-Q",
        filed=date(2026, 10, 30),
    )
    restated = original.model_copy(
        update={
            "start": date(2026, 1, 5),
            "val": 800,
            "accn": "0001000001-27-000010",
            "filed": date(2027, 3, 1),
        }
    )

    assert _differs_as_of(
        [original, restated], latest=restated, day=date(2027, 2, 15), start=date(2026, 1, 1)
    )


async def test_says_a_share_count_reported_only_in_10_qs_is_not_derived_for_a_ttm(
    call_tool: CallTool, persistence: Persistence
) -> None:
    counts = [
        quarter("2026-06-27", 14_948_500_000, start="2026-03-29"),
        quarter("2026-03-28", 14_994_082_000, start="2025-12-28"),
        quarter("2025-12-27", 15_150_865_000, start="2025-09-28"),
    ]
    load(
        persistence,
        apple_facts(
            WeightedAverageNumberOfDilutedSharesOutstanding=concept(
                "Weighted average diluted shares", "shares", counts
            )
        ),
    )

    result = await call_tool(
        "get_financials",
        {"companies": ["AAPL"], "metrics": ["shares_diluted"], "period_type": "ttm", "periods": 2},
    )

    reasons = [missing.reason for missing in financials(result).missing]
    assert "not_derived" in reasons
    assert any(
        "2026-06-27" in missing.message and "not derived" in missing.message
        for missing in financials(result).missing
    )
