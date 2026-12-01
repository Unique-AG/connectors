from collections.abc import Mapping
from datetime import date

from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import MetricAcrossCompaniesResult
from edgar_mcp.contexts.financials.across_companies import _filings_still_open
from tests.conftest import CallTool
from tests.fake_sec import FakeSec

FRAMES = "https://data.sec.gov/api/xbrl/frames"
APPLE = {"accn": "0000320193-25-000079", "cik": 320193, "entityName": "Apple Inc."}
MICROSOFT = {"accn": "0000950170-25-100235", "cik": 789019, "entityName": "MICROSOFT CORP"}
# A railroad that tagged one segment's revenue as its total.
RAILROAD = {"accn": "0000934612-26-000004", "cik": 934612, "entityName": "Northwind Rail LLC"}
BANK = {"accn": "0001341317-26-000011", "cik": 1341317, "entityName": "Bridgewater Bancshares Inc"}
FISCAL_2025 = {"start": "2024-09-29", "end": "2025-09-27"}
CALENDAR_2025 = {"start": "2025-01-01", "end": "2025-12-31"}


def frame(*facts: Mapping[str, object]) -> dict[str, object]:
    return {"taxonomy": "us-gaap", "label": "Revenues", "data": [dict(fact) for fact in facts]}


def serve(sec: FakeSec, concept: str, body: dict[str, object], *, unit: str = "USD") -> None:
    sec.answers[f"{FRAMES}/us-gaap/{concept}/{unit}/CY2025.json"] = lambda: body


def ranked(result: dict[str, object]) -> MetricAcrossCompaniesResult:
    return MetricAcrossCompaniesResult.model_validate(result)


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
        "https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/"
        "0000320193-25-000079-index.htm"
    )
    assert any("fits each company's own period to CY2025" in note for note in result.notes)
    assert any(note.startswith("For 1 company, a later concept") for note in result.notes)


async def test_ranks_the_smallest_first_when_asked(call_tool: CallTool, sec: FakeSec) -> None:
    serve(
        sec,
        "Revenues",
        frame(
            MICROSOFT | CALENDAR_2025 | {"val": 305_453_000_000},
            APPLE | FISCAL_2025 | {"val": 416_161_000_000},
        ),
    )

    result = ranked(
        await call_tool(
            "get_metric_across_companies",
            {"metric": "us-gaap:Revenues", "period": "CY2025", "order": "asc"},
        )
    )

    assert [row.company.name for row in result.values] == ["MICROSOFT CORP", "Apple Inc."]
    assert [url for url in sec.urls() if url.startswith(FRAMES)] == [
        f"{FRAMES}/us-gaap/Revenues/USD/CY2025.json"
    ]


async def test_leaves_out_a_bank_whose_contract_revenue_is_its_fees(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(
        sec,
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        frame(
            APPLE | FISCAL_2025 | {"val": 416_161_000_000},
            BANK | CALENDAR_2025 | {"val": 1_660_000_000},
        ),
    )
    serve(sec, "InterestIncomeExpenseNet", frame(BANK | CALENDAR_2025 | {"val": 6_950_000_000}))

    result = ranked(
        await call_tool("get_metric_across_companies", {"metric": "revenue", "period": "CY2025"})
    )

    assert [row.company.name for row in result.values] == ["Apple Inc."]
    assert any(
        note.startswith(
            "Left out as banks and others whose interest income exceeds contract revenue: 1 company"
        )
        for note in result.notes
    )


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

    assert [row.value for row in result.values] == [7.46]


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
