from collections.abc import Mapping
from datetime import date
from datetime import datetime
from datetime import UTC

from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import MetricAcrossCompaniesResult
from edgar_mcp.contexts.financials.across_companies import _filings_still_open
from edgar_mcp.contexts.financials.aliases import is_scale_slip
from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import Persistence
from tests.conftest import CallTool
from tests.fake_facts import apple_facts
from tests.fake_facts import concept
from tests.fake_facts import entry
from tests.fake_facts import fact
from tests.fake_sec import FakeSec
from tests.offline_server import FakeCompanyFactsStore

FRAMES = "https://data.sec.gov/api/xbrl/frames"
APPLE = {"accn": "0000320193-25-000079", "cik": 320193, "entityName": "Apple Inc."}
# The 10-K that last reported Apple's fiscal 2025, as get_financials links it.
APPLE_LATEST_10_K = "0000320193-26-000026"
MICROSOFT = {"accn": "0000950170-25-100235", "cik": 789019, "entityName": "MICROSOFT CORP"}
# A railroad that tagged one segment's revenue as its total.
RAILROAD = {"accn": "0000934612-26-000004", "cik": 934612, "entityName": "Northwind Rail LLC"}
BANK_10_K = "0001341317-26-000011"
BANK = {"accn": BANK_10_K, "cik": 1341317, "entityName": "Bridgewater Bancshares Inc"}
FISCAL_2025 = {"start": "2024-09-29", "end": "2025-09-27"}
CALENDAR_2025 = {"start": "2025-01-01", "end": "2025-12-31"}


@pytest.fixture(autouse=True)
def loaded(persistence: Persistence) -> FakeCompanyFactsStore:
    store = persistence.company_facts
    assert isinstance(store, FakeCompanyFactsStore)
    store.entries = {320193: entry(320193, apple_facts())}
    store.load = CompanyFactsLoad(loaded_file_modified_at=datetime(2026, 11, 28, 6, 12, tzinfo=UTC))
    return store


def frame(*facts: Mapping[str, object]) -> dict[str, object]:
    return {"taxonomy": "us-gaap", "label": "Revenues", "data": [dict(fact) for fact in facts]}


def serve(sec: FakeSec, concept: str, body: dict[str, object], *, unit: str = "USD") -> None:
    sec.answers[f"{FRAMES}/us-gaap/{concept}/{unit}/CY2025.json"] = lambda: body


def ranked(result: dict[str, object]) -> MetricAcrossCompaniesResult:
    return MetricAcrossCompaniesResult.model_validate(result)


def rows(result: MetricAcrossCompaniesResult) -> list[tuple[str, float, bool]]:
    return [(row.company.name, row.value, row.checked) for row in result.values]


def has_note(result: MetricAcrossCompaniesResult, start: str) -> bool:
    return any(note.startswith(start) for note in result.notes)


async def test_ranks_companies_by_an_alias_answered_per_company(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(
        sec,
        "Revenues",
        frame(
            MICROSOFT | CALENDAR_2025 | {"val": 305_453_000_000},
            RAILROAD | CALENDAR_2025 | {"val": 105_000_000},
        ),
    )
    serve(
        sec,
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        frame(
            APPLE | FISCAL_2025 | {"val": 416_161_000_000},
            RAILROAD | CALENDAR_2025 | {"val": 23_421_000_000},
        ),
    )

    result = ranked(
        await call_tool(
            "get_metric_across_companies", {"metric": "revenue", "period": "CY2025", "limit": 2}
        )
    )

    assert [(row.rank, row.company.name, row.value) for row in result.values] == [
        (1, "Apple Inc.", 416_161_000_000),
        (2, "MICROSOFT CORP", 305_453_000_000),
    ]
    assert result.companies_reporting == 3
    apple = result.values[0]
    assert apple.company.ticker == "AAPL"
    assert apple.title == "Apple Inc. revenue, 2024-09-29 to 2025-09-27"
    assert apple.url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/"
        "0000320193-26-000026-index.htm"
    )
    assert has_note(result, "The SEC fits each company's own period to CY2025")
    assert has_note(result, "For 1 company, a later concept's revenue at least 3 times")


async def test_marks_a_quarter_it_derived_from_year_to_date_figures(
    call_tool: CallTool, sec: FakeSec
) -> None:
    quarter = {"start": "2025-12-28", "end": "2026-03-28", "accn": "0000320193-26-000013"}
    sec.answers[
        f"{FRAMES}/us-gaap/NetCashProvidedByUsedInOperatingActivities/USD/CY2026Q1.json"
    ] = lambda: frame(APPLE | quarter | {"val": 28_702_000_000})

    result = ranked(
        await call_tool(
            "get_metric_across_companies", {"metric": "operating_cash_flow", "period": "CY2026Q1"}
        )
    )

    apple = result.values[0]
    assert (apple.value, apple.checked, apple.derived) == (28_702_000_000, True, True)
    assert apple.derivation == (
        "6 months to 2026-03-28 − 3 months to 2025-12-27 from 0000320193-26-000006"
    )
    assert apple.title == "Apple Inc. operating_cash_flow, 2025-12-28 to 2026-03-28 (derived)"


async def test_takes_the_10_k_figure_in_place_of_a_proxys_and_ranks_by_it(
    call_tool: CallTool, sec: FakeSec
) -> None:
    proxy = {"accn": "0000320193-26-000011", "cik": 320193, "entityName": "Apple Inc."}
    serve(
        sec,
        "Revenues",
        frame(
            proxy | FISCAL_2025 | {"val": 416_161_000_000_000},
            MICROSOFT | CALENDAR_2025 | {"val": 420_000_000_000},
        ),
    )

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert rows(result) == [
        ("MICROSOFT CORP", 420_000_000_000, False),
        ("Apple Inc.", 416_161_000_000, True),
    ]
    assert result.values[1].accession == APPLE_LATEST_10_K
    assert has_note(result, "For 1 company, that figure differed from the frame's")
    assert has_note(
        result, "Shown as the frame has it, not checked: 1 company not in the loaded company facts"
    )


async def test_leaves_out_a_company_get_financials_counts_as_a_bank(
    call_tool: CallTool, sec: FakeSec, loaded: FakeCompanyFactsStore
) -> None:
    filed = "2026-02-20"
    fees = fact("2025-12-31", 1_660_000_000, BANK_10_K, start="2025-01-01", filed=filed)
    interest = fact("2025-12-31", 6_950_000_000, BANK_10_K, start="2025-01-01", filed=filed)
    loaded.entries[1341317] = entry(
        1341317,
        {
            "cik": 1341317,
            "entityName": "Bridgewater Bancshares Inc",
            "facts": {
                "us-gaap": {
                    "RevenueFromContractWithCustomerExcludingAssessedTax": concept(
                        "Fees", "USD", [fees]
                    ),
                    "InterestIncomeExpenseNet": concept("Net interest income", "USD", [interest]),
                }
            },
        },
    )
    serve(
        sec,
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        frame(
            APPLE | FISCAL_2025 | {"val": 416_161_000_000},
            BANK | CALENDAR_2025 | {"val": 1_660_000_000},
        ),
    )

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert rows(result) == [("Apple Inc.", 416_161_000_000, True)]
    assert has_note(result, "Left out as banks and others whose contract revenue leaves out")
    assert f"{FRAMES}/us-gaap/InterestIncomeExpenseNet/USD/CY2025.json" not in sec.urls()


async def test_ranks_net_interest_income_when_asked_for_it(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(sec, "InterestIncomeExpenseNet", frame(BANK | CALENDAR_2025 | {"val": 6_950_000_000}))

    result = ranked(
        await call_tool(
            "get_metric_across_companies",
            {"metric": "us-gaap:InterestIncomeExpenseNet", "period": "CY2025"},
        )
    )

    assert rows(result) == [("Bridgewater Bancshares Inc", 6_950_000_000, False)]
    assert result.reason is None


async def test_leaves_out_a_subsidiary_repeating_its_parents_figure(
    call_tool: CallTool, sec: FakeSec
) -> None:
    subsidiary = APPLE | {"cik": 1999999}
    serve(
        sec,
        "Revenues",
        frame(
            subsidiary | FISCAL_2025 | {"val": 416_161_000_000},
            APPLE | FISCAL_2025 | {"val": 416_161_000_000},
        ),
    )

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert [row.company.cik for row in result.values] == [320193]
    assert result.companies_reporting == 1
    assert has_note(result, "Left out as repeating another company's figure under its name")


async def test_ranks_the_smallest_revenue_first_leaving_out_zero_and_negative_ones(
    call_tool: CallTool, sec: FakeSec
) -> None:
    fund = {"accn": "0001327068-26-000004", "cik": 1327068, "entityName": "Commodity Fund LP"}
    shell = {"accn": "0001900001-26-000002", "cik": 1900001, "entityName": "Blank Check Corp"}
    serve(
        sec,
        "Revenues",
        frame(
            MICROSOFT | CALENDAR_2025 | {"val": 305_453_000_000},
            APPLE | FISCAL_2025 | {"val": 416_161_000_000},
            fund | CALENDAR_2025 | {"val": -56_200_000},
            shell | CALENDAR_2025 | {"val": 0},
        ),
    )

    result = ranked(
        await call_tool(
            "get_metric_across_companies",
            {"metric": "revenue", "period": "CY2025", "order": "asc"},
        )
    )

    assert [row.company.name for row in result.values] == ["MICROSOFT CORP", "Apple Inc."]
    assert has_note(result, "Left out as their revenue is zero or negative: 2 companies")


async def test_ranks_a_positive_revenue_of_a_later_concept_over_a_first_one_of_zero(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(sec, "Revenues", frame(APPLE | FISCAL_2025 | {"val": 0}))
    serve(
        sec,
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        frame(APPLE | FISCAL_2025 | {"val": 416_161_000_000}),
    )

    result = ranked(
        await call_tool(
            "get_metric_across_companies",
            {"metric": "revenue", "period": "CY2025", "order": "asc"},
        )
    )

    assert rows(result) == [("Apple Inc.", 416_161_000_000, True)]
    assert has_note(result, "For 1 company, a later concept's positive revenue answers")
    assert not has_note(result, "Left out as their revenue is zero or negative")


async def test_reads_no_ifrs_frame_and_says_ifrs_filers_are_missing(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(sec, "Revenues", frame(APPLE | FISCAL_2025 | {"val": 416_161_000_000}))

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert not [url for url in sec.urls() if "/ifrs-full/" in url]
    assert has_note(result, "Frames hold US GAAP filers only")


async def test_takes_a_later_net_income_when_the_first_is_a_thousand_times_off(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(sec, "NetIncomeLoss", frame(MICROSOFT | CALENDAR_2025 | {"val": 4_433}))
    serve(
        sec,
        "NetIncomeLossAvailableToCommonStockholdersBasic",
        frame(MICROSOFT | CALENDAR_2025 | {"val": 4_426_000_000}),
    )

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "net_income", "period": "CY2025"})
    )

    assert [row.value for row in result.values] == [4_426_000_000]
    assert has_note(result, "For 1 company, a later concept answers instead of a net income")


async def test_keeps_the_first_revenue_when_a_later_one_is_it_a_thousand_times_over(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(sec, "Revenues", frame(RAILROAD | CALENDAR_2025 | {"val": 103_536_000}))
    serve(
        sec,
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        frame(RAILROAD | CALENDAR_2025 | {"val": 103_536_000_000}),
    )

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert [row.value for row in result.values] == [103_536_000]
    assert not has_note(result, "For 1 company, a later concept's revenue")


async def test_names_a_listed_company_as_the_sec_ticker_file_does(
    call_tool: CallTool, sec: FakeSec
) -> None:
    co_registrant = APPLE | {"entityName": "Apple Finance LLC"}
    serve(sec, "Revenues", frame(co_registrant | FISCAL_2025 | {"val": 416_161_000_000}))

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert result.values[0].company.name == "Apple Inc."
    assert result.values[0].title.startswith("Apple Inc. revenue,")


async def test_shows_the_frames_figures_unchecked_before_the_first_load(
    call_tool: CallTool, sec: FakeSec, loaded: FakeCompanyFactsStore
) -> None:
    loaded.load = CompanyFactsLoad()
    serve(sec, "Revenues", frame(APPLE | FISCAL_2025 | {"val": 416_161_000_000}))

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert rows(result) == [("Apple Inc.", 416_161_000_000, False)]
    assert result.values[0].accession == APPLE["accn"]
    assert has_note(result, "Shown as the frame has it, not checked: 1 company as company facts")


async def test_stops_checking_when_the_call_is_nearly_out_of_time(
    call_tool: CallTool, sec: FakeSec, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve(sec, "Revenues", frame(APPLE | FISCAL_2025 | {"val": 416_161_000_000}))
    monkeypatch.setattr("edgar_mcp.contexts.financials.across_companies.seconds_left", lambda: 1.0)

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert rows(result) == [("Apple Inc.", 416_161_000_000, False)]
    assert has_note(result, "Shown as the frame has it, not checked: 1 company left when the time")


async def test_fails_with_the_secs_error_when_one_frame_fails(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(sec, "Revenues", frame(APPLE | FISCAL_2025 | {"val": 416_161_000_000}))
    serve(sec, "RevenuesNetOfInterestExpense", {"data": "not a list"})

    with pytest.raises(ToolError, match="Unexpected answer from the SEC"):
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})


async def test_reads_per_share_figures_from_their_frame(call_tool: CallTool, sec: FakeSec) -> None:
    serve(
        sec,
        "EarningsPerShareDiluted",
        frame(APPLE | FISCAL_2025 | {"val": 7.46}),
        unit="USD-per-shares",
    )

    result = ranked(
        await call_tool(
            "get_metric_across_companies",
            {"metric": "us-gaap:EarningsPerShareDiluted", "period": "CY2025", "unit": "USD/shares"},
        )
    )

    assert rows(result) == [("Apple Inc.", 7.46, True)]


async def test_says_when_no_company_reported_it(call_tool: CallTool, sec: FakeSec) -> None:
    result = ranked(
        await call_tool(
            "get_metric_across_companies", {"metric": "total_assets", "period": "CY2025"}
        )
    )

    assert (result.reason, result.values) == ("no_data", [])
    assert "CY2025Q4I" in result.notes[0]
    assert "https://www.sec.gov/files/company_tickers.json" not in sec.urls()


async def test_reads_each_frame_once_a_day(call_tool: CallTool, sec: FakeSec) -> None:
    serve(sec, "Revenues", frame(APPLE | FISCAL_2025 | {"val": 416_161_000_000}))
    arguments: dict[str, object] = {"metric": "us-gaap:Revenues", "period": "CY2025"}

    await call_tool("get_metric_across_companies", arguments)
    await call_tool("get_metric_across_companies", arguments)

    assert sec.urls().count(f"{FRAMES}/us-gaap/Revenues/USD/CY2025.json") == 1


async def test_asks_for_a_frame_the_sec_does_not_have_once_a_day(
    call_tool: CallTool, sec: FakeSec
) -> None:
    arguments: dict[str, object] = {"metric": "us-gaap:SalesRevenueNet", "period": "CY2025"}

    await call_tool("get_metric_across_companies", arguments)
    result = ranked(await call_tool("get_metric_across_companies", arguments))

    assert result.reason == "no_data"
    assert sec.urls().count(f"{FRAMES}/us-gaap/SalesRevenueNet/USD/CY2025.json") == 1


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"metric": "ebitda", "period": "CY2025"}, "Use find_metrics"),
        ({"metric": "revenue", "period": "FY2025"}, "pattern"),
    ],
    ids=["unknown metric", "not a calendar period"],
)
async def test_refuses_a_metric_or_period_it_cannot_read(
    call_tool: CallTool, arguments: dict[str, object], message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        await call_tool("get_metric_across_companies", arguments)


@pytest.mark.parametrize(
    ("period", "today", "open_"),
    [
        ("CY2025", date(2026, 9, 30), True),
        ("CY2025", date(2026, 10, 1), False),
        ("CY2026Q3", date(2026, 12, 31), True),
        ("CY2026Q3", date(2027, 1, 1), False),
        ("CY2025Q4I", date(2026, 3, 31), True),
        ("CY2025Q4I", date(2026, 4, 1), False),
    ],
)
def test_filings_stay_open_three_months_after_a_period(
    period: str, today: date, open_: bool
) -> None:
    assert _filings_still_open(period, today=today) is open_


async def test_ranks_a_figure_the_check_moves_above_one_shown_before_it(
    call_tool: CallTool, sec: FakeSec
) -> None:
    proxy = {"accn": "0000320193-26-000011", "cik": 320193, "entityName": "Apple Inc."}
    serve(
        sec,
        "Revenues",
        frame(
            MICROSOFT | CALENDAR_2025 | {"val": 305_453_000_000},
            proxy | FISCAL_2025 | {"val": 300_000_000_000},
        ),
    )

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert [(row.rank, row.company.name, row.value) for row in result.values] == [
        (1, "Apple Inc.", 416_161_000_000),
        (2, "MICROSOFT CORP", 305_453_000_000),
    ]


async def test_puts_a_figure_the_check_changes_even_slightly_back_in_the_order(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(
        sec,
        "Revenues",
        frame(
            APPLE | FISCAL_2025 | {"val": 416_200_000_000},
            MICROSOFT | CALENDAR_2025 | {"val": 416_180_000_000},
        ),
    )

    result = ranked(
        await call_tool(
            "get_metric_across_companies", {"metric": "revenue", "period": "CY2025", "limit": 1}
        )
    )

    assert rows(result) == [("MICROSOFT CORP", 416_180_000_000, False)]
    assert not has_note(result, "For 1 company, that figure differed")


async def test_keeps_a_bank_without_the_figure_unchecked_outside_a_revenue_ranking(
    call_tool: CallTool, sec: FakeSec, loaded: FakeCompanyFactsStore
) -> None:
    filed = "2026-02-20"
    fees = fact("2025-12-31", 1_660_000_000, BANK_10_K, start="2025-01-01", filed=filed)
    interest = fact("2025-12-31", 6_950_000_000, BANK_10_K, start="2025-01-01", filed=filed)
    loaded.entries[1341317] = entry(
        1341317,
        {
            "cik": 1341317,
            "entityName": "Bridgewater Bancshares Inc",
            "facts": {
                "us-gaap": {
                    "RevenueFromContractWithCustomerExcludingAssessedTax": concept(
                        "Fees", "USD", [fees]
                    ),
                    "InterestIncomeExpenseNet": concept("Net interest income", "USD", [interest]),
                }
            },
        },
    )
    sec.answers[f"{FRAMES}/us-gaap/Assets/USD/CY2025Q4I.json"] = lambda: frame(
        BANK | {"end": "2025-12-31", "val": 5_000_000_000}
    )

    result = ranked(
        await call_tool(
            "get_metric_across_companies", {"metric": "total_assets", "period": "CY2025Q4I"}
        )
    )

    assert rows(result) == [("Bridgewater Bancshares Inc", 5_000_000_000, False)]


@pytest.mark.parametrize(
    ("one", "other", "slip"),
    [(990, 1, True), (1010, 1, True), (990_000, 1, True), (1_010_000, 1, True), (989, 1, False)],
)
def test_counts_a_scale_slip_at_the_one_percent_edge(one: float, other: float, slip: bool) -> None:
    assert is_scale_slip(one, other) is slip
