import base64
from datetime import date
import re

from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import InstitutionalHoldingsResult
from edgar_mcp.contexts.holdings.institutional import _due_date
from tests.conftest import CallTool
from tests.fake_holdings import AMENDER_CIK
from tests.fake_holdings import AMENDER_FILES
from tests.fake_holdings import BANK_CIK
from tests.fake_holdings import BANK_FILES
from tests.fake_holdings import BANK_PAGES
from tests.fake_holdings import BANK_Q3_2024_RESTATED
from tests.fake_holdings import BUSY_CIK
from tests.fake_holdings import BUSY_FILES
from tests.fake_holdings import document_url
from tests.fake_holdings import HOLDINGS_PAGES
from tests.fake_holdings import LATE_CIK
from tests.fake_holdings import LATE_FILES
from tests.fake_holdings import LATE_PAGES
from tests.fake_holdings import LATE_Q3_2026
from tests.fake_holdings import MANAGER_CIK
from tests.fake_holdings import manager_submissions
from tests.fake_holdings import Q1_2026_RESTATED
from tests.fake_holdings import Q2_2026
from tests.fake_holdings import Q2_2026_NEW_HOLDINGS
from tests.fake_holdings import Q3_2025
from tests.fake_holdings import Q3_2025_UNSTRUCTURED_AMENDMENT
from tests.fake_holdings import Q3_2026
from tests.fake_holdings import Q4_2025_ONLY_AMENDMENT
from tests.fake_sec import FakeSec

MANAGER = str(MANAGER_CIK)
SEC_ERROR_PAGE = b"<html><body>Your request originates from an undeclared tool.</body></html>"


@pytest.fixture(autouse=True)
def manager_filings(sec: FakeSec) -> None:
    sec.answers[f"https://data.sec.gov/submissions/CIK{MANAGER_CIK:010}.json"] = manager_submissions
    for url, answer in {**BANK_FILES, **BUSY_FILES, **AMENDER_FILES, **LATE_FILES}.items():
        sec.answers[url] = lambda answer=answer: answer
    sec.pages = {**HOLDINGS_PAGES, **BANK_PAGES, **LATE_PAGES}


def positions(result: dict[str, object]) -> list[dict[str, object]]:
    listed = result["positions"]
    assert isinstance(listed, list)
    return listed  # pyright: ignore[reportUnknownVariableType]


def filing(result: dict[str, object]) -> dict[str, object]:
    found = result["filing"]
    assert isinstance(found, dict)
    return found  # pyright: ignore[reportUnknownVariableType]


async def test_answers_the_latest_quarter_largest_position_first(call_tool: CallTool) -> None:
    result = await call_tool("get_institutional_holdings", {"manager": MANAGER})

    assert result["quarter"] == "2026-Q3"
    assert filing(result)["accession"] == Q3_2026
    assert "Since 2026-Q4, Example Capital Management LLC files 13F-NT notices" in str(
        result["notes"]
    )
    assert filing(result)["title"] == "Example Capital Management LLC 13F-HR, 2026-11-14"
    assert result["total_value_usd"] == 9_000_000
    assert result["positions_count"] == 3
    assert positions(result)[0] == {
        "title": "Example Capital Management LLC 13F-HR 2026-Q3: CONTOSO LTD COM",
        "issuer": "CONTOSO LTD",
        "title_of_class": "COM",
        "cusip": "987654321",
        "value_usd": 5_000_000,
        "shares": 10_000,
        "principal_amount": None,
        "put_call": None,
        "discretion": "DFND",
        "other_managers": None,
        "voting_sole": 10_000,
        "voting_shared": 0,
        "voting_none": 0,
        "url": "https://www.sec.gov/Archives/edgar/data/1234500/000123450026000030/"
        "0001234500-26-000030-index.htm",
    }


@pytest.mark.parametrize(
    ("quarter", "titles"),
    [
        (
            "2026-Q3",
            [
                "Example Capital Management LLC 13F-HR 2026-Q3: CONTOSO LTD COM",
                "Example Capital Management LLC 13F-HR 2026-Q3: NORTHWIND TRADERS COM (DFND)",
                "Example Capital Management LLC 13F-HR 2026-Q3: NORTHWIND TRADERS COM (DFND, "
                "other managers 2)",
            ],
        ),
        (
            "2025-Q3",
            [
                "Example Capital Management LLC 13F-HR 2025-Q3: CONTOSO LTD COM (DFND), row 1",
                "Example Capital Management LLC 13F-HR 2025-Q3: CONTOSO LTD COM (DFND), row 2",
                "Example Capital Management LLC 13F-HR 2025-Q3: NORTHWIND TRADERS COM",
            ],
        ),
    ],
)
async def test_titles_each_position_uniquely_so_each_is_its_own_citation(
    call_tool: CallTool, quarter: str, titles: list[str]
) -> None:
    result = await call_tool("get_institutional_holdings", {"manager": MANAGER, "quarter": quarter})

    assert [row["title"] for row in positions(result)] == titles
    assert {row["url"] for row in positions(result)} == {filing(result)["url"]}


async def test_pages_through_the_positions_with_its_cursor(call_tool: CallTool) -> None:
    first = await call_tool("get_institutional_holdings", {"manager": MANAGER, "limit": 2})
    second = await call_tool(
        "get_institutional_holdings",
        {"manager": MANAGER, "limit": 2, "cursor": first["next_cursor"]},
    )

    values = [row["value_usd"] for row in positions(first) + positions(second)]
    assert values == [5_000_000, 3_000_000, 1_000_000]
    assert second["next_cursor"] is None


async def test_reads_a_quarter_s_restatement_in_place_of_its_report(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2026-q1"}
    )

    assert filing(result)["accession"] == Q1_2026_RESTATED
    assert result["total_value_usd"] == 3_500_000


async def test_names_an_amendment_that_only_adds_holdings(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2026-Q2"}
    )

    assert filing(result)["accession"] == Q2_2026
    assert f"The amendment {Q2_2026_NEW_HOLDINGS}, filed 2026-09-01, adds holdings" in str(
        result["notes"]
    )


async def test_never_answers_with_an_amendment_that_only_adds_holdings(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2025-Q4"}
    )

    assert result["reason"] == "no_matching_filings"
    assert result["filing"] is None
    assert result["total_value_usd"] is None
    notes = str(result["notes"])
    assert "13F-HR for 2025-Q4 was not found, only amendments that add holdings" in notes
    assert f"The amendment {Q4_2025_ONLY_AMENDMENT}, filed 2026-02-20, adds holdings" in notes


async def test_never_says_an_amendment_of_unknown_type_adds_holdings_when_it_is_all_there_is(
    call_tool: CallTool, sec: FakeSec
) -> None:
    cover = document_url(Q4_2025_ONLY_AMENDMENT, "primary_doc.xml")
    sec.pages[cover] = re.sub(rb"<amendmentInfo>.*</amendmentInfo>", b"", sec.pages[cover])

    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2025-Q4"}
    )

    assert result["reason"] == "no_matching_filings"
    assert result["filing"] is None
    notes = str(result["notes"])
    assert (
        "Example Capital Management LLC's 13F-HR for 2025-Q4 was not found, only amendments to "
        "it, which the notes below describe."
    ) in notes
    assert "adds holdings" not in notes


async def test_names_an_amendment_whose_type_it_cannot_read(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2025-Q3"}
    )

    assert filing(result)["accession"] == Q3_2025
    assert (
        f"The amendment {Q3_2025_UNSTRUCTURED_AMENDMENT}, filed 2025-12-01, has no structured "
        "cover page"
    ) in str(result["notes"])


async def test_names_an_amendment_whose_cover_names_no_type_rather_than_saying_it_adds(
    call_tool: CallTool, sec: FakeSec
) -> None:
    cover = document_url(Q2_2026_NEW_HOLDINGS, "primary_doc.xml")
    sec.pages[cover] = re.sub(rb"<amendmentInfo>.*</amendmentInfo>", b"", sec.pages[cover])

    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2026-Q2"}
    )

    notes = str(result["notes"])
    assert filing(result)["accession"] == Q2_2026
    assert f"The amendment {Q2_2026_NEW_HOLDINGS}, filed 2026-09-01, has no structured" in notes
    assert f"The amendment {Q2_2026_NEW_HOLDINGS}, filed 2026-09-01, adds holdings" not in notes


async def test_answers_the_latest_quarter_rather_than_an_old_one_filed_late(
    call_tool: CallTool,
) -> None:
    result = await call_tool("get_institutional_holdings", {"manager": str(LATE_CIK)})

    assert result["quarter"] == "2026-Q3"
    assert filing(result)["accession"] == LATE_Q3_2026


async def test_answers_not_searched_when_the_newest_filings_read_are_all_amendments(
    call_tool: CallTool,
) -> None:
    result = await call_tool("get_institutional_holdings", {"manager": str(AMENDER_CIK)})

    assert result["reason"] == "not_searched"
    assert result["filing"] is None
    assert result["notes"] == [
        "Example Amending Advisers's filings back to 2026-04-06 report quarters up to 2024-Q3, "
        "but an older filing can report a later quarter; older ones were not read. Pass a quarter "
        "to read that quarter's."
    ]


async def test_shows_values_reported_in_thousands_in_dollars(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2022-Q3"}
    )

    assert positions(result)[0]["value_usd"] == 2_500_000
    assert "This 13F reported values in thousands of dollars" in str(result["notes"])
    assert "may have written thousands" not in str(result["notes"])


async def test_warns_without_rescaling_when_share_prices_say_dollars_are_thousands(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2025-Q2"}
    )

    assert [row["value_usd"] for row in positions(result)] == [500_000, 400, 300]
    assert (
        "2 of the 3 share rows imply a price under $1 a share, as values in thousands of dollars "
        "would: this filer may have written thousands, and the values may be 1,000 times too small."
    ) in str(result["notes"])


async def test_says_a_report_leaves_out_confidential_positions_and_is_a_combination_report(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2026-Q2"}
    )

    notes = str(result["notes"])
    assert (
        "Example Capital Management LLC left out of this 13F positions it asked the SEC to keep "
        "confidential, so it is not the whole portfolio."
    ) in notes
    assert (
        "This is a combination report: other managers report part of Example Capital Management "
        "LLC's holdings in their own 13F-HR: Northwind Advisors LLC, so total_value_usd is not all "
        "it manages."
    ) in notes


async def test_says_when_the_summary_page_disagrees_with_the_information_table(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2026-Q1"}
    )

    assert result["total_value_usd"] == 3_500_000
    assert (
        "The 13F's summary page gives 2 rows worth 7,000,000 dollars; its information table, read "
        "here, has 1 row worth 3,500,000 dollars."
    ) in str(result["notes"])


async def test_adds_no_cover_note_to_a_complete_report_that_matches_its_summary(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2026-Q3"}
    )

    assert result["notes"] == [
        "Each position is a row of the filing: the same security can appear in several rows, "
        "split by investment discretion or by the other managers it is reported for."
    ]


async def test_answers_a_filing_without_an_information_table_with_a_reason(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2012-Q3"}
    )

    assert result["reason"] == "not_structured"
    assert positions(result) == []


async def test_answers_a_quarter_not_filed_yet_with_its_due_date_and_the_latest(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2027-Q1"}
    )

    assert result["reason"] == "no_matching_filings"
    assert result["filing"] is None
    assert result["notes"] == [
        "Example Capital Management LLC's 13F-HR for 2027-Q1 is due by 2027-05-17, 45 days after "
        "the quarter's end or the next business day, and has not been filed. Its latest is "
        "2026-Q3."
    ]


@pytest.mark.parametrize(
    ("period", "due"),
    [
        (date(2028, 3, 31), date(2028, 5, 15)),
        (date(2027, 3, 31), date(2027, 5, 17)),
        (date(2025, 12, 31), date(2026, 2, 17)),
    ],
    ids=["a_weekday", "a_saturday", "a_saturday_before_presidents_day"],
)
def test_moves_a_13f_due_date_past_a_weekend_and_a_holiday(period: date, due: date) -> None:
    assert _due_date(period) == due


async def test_answers_an_old_quarter_not_reported_with_the_latest(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2024-Q2"}
    )

    assert result["reason"] == "no_matching_filings"
    assert result["notes"] == [
        "Example Capital Management LLC filed no 13F-HR for 2024-Q2. Its latest is 2026-Q3."
    ]


async def test_finds_a_bank_s_report_of_years_ago_and_says_how_far_it_read_amendments(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": str(BANK_CIK), "quarter": "2024-Q3"}
    )

    assert filing(result)["accession"] == BANK_Q3_2024_RESTATED
    assert result["total_value_usd"] == 2_000
    assert (
        "Later filings were read back to 2025-06-01: one filed from 2024-11-20 to "
        "2025-06-01 is not included."
    ) in str(result["notes"])


async def test_never_says_a_quarter_went_unreported_while_later_filings_went_unread(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": str(BANK_CIK), "quarter": "2024-Q2"}
    )

    assert result["reason"] == "not_searched"
    assert result["filing"] is None
    notes = InstitutionalHoldingsResult.model_validate(result).notes
    assert notes[0] == "Example Bancorp's 13F-HR for 2024-Q2 was not found among the filings read."
    assert not any("filed no 13F-HR" in note for note in notes)


async def test_never_answers_no_report_over_filings_of_the_due_window_it_did_not_read(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": str(BUSY_CIK), "quarter": "2025-Q1"}
    )

    assert result["reason"] == "not_searched"
    assert result["filing"] is None
    assert (
        "Example Busy Holdings files so many filings that those filed from 2025-03-31 to "
        "2025-04-11, when this period's 13F-HR was due, were not all read"
    ) in str(result["notes"])


async def test_answers_a_quarter_reported_by_another_manager_with_a_reason(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2026-Q4"}
    )

    assert result["reason"] == "no_matching_filings"
    assert result["notes"] == [
        "Example Capital Management LLC filed a 13F-NT notice for 2026-Q4: its holdings are "
        "reported in another manager's 13F-HR."
    ]


async def test_answers_a_company_that_files_no_13f_with_a_reason(call_tool: CallTool) -> None:
    result = await call_tool("get_institutional_holdings", {"manager": "AAPL"})

    assert result["reason"] == "no_matching_filings"
    assert "Apple Inc. has filed no 13F-HR" in str(result["notes"])


async def test_refuses_a_cursor_of_another_quarter(call_tool: CallTool) -> None:
    first = await call_tool("get_institutional_holdings", {"manager": MANAGER, "limit": 1})

    with pytest.raises(ToolError, match="Invalid cursor"):
        await call_tool(
            "get_institutional_holdings",
            {"manager": MANAGER, "quarter": "2026-Q2", "cursor": first["next_cursor"]},
        )


@pytest.mark.parametrize("quarter", ["0000-Q1", "1992-Q4", "9997-Q1"])
async def test_refuses_a_year_outside_the_supported_range(
    call_tool: CallTool, quarter: str
) -> None:
    with pytest.raises(ToolError, match="is not a quarter"):
        await call_tool("get_institutional_holdings", {"manager": MANAGER, "quarter": quarter})


async def test_refuses_a_cursor_whose_offset_is_not_ascii_digits(call_tool: CallTool) -> None:
    first = await call_tool("get_institutional_holdings", {"manager": MANAGER, "limit": 1})
    accession = base64.urlsafe_b64decode(str(first["next_cursor"])).decode().split("|")[0]
    forged = base64.urlsafe_b64encode(f"{accession}|\u00b2".encode()).decode()

    with pytest.raises(ToolError, match="Invalid cursor"):
        await call_tool("get_institutional_holdings", {"manager": MANAGER, "cursor": forged})


async def test_fails_on_an_error_page_in_place_of_the_table_and_reads_it_next_time(
    call_tool: CallTool, sec: FakeSec
) -> None:
    table = document_url(Q3_2026, "table.xml")
    sec.pages = {**HOLDINGS_PAGES, table: SEC_ERROR_PAGE}

    with pytest.raises(ToolError, match="not a 13F information table"):
        await call_tool("get_institutional_holdings", {"manager": MANAGER})
    sec.pages = HOLDINGS_PAGES
    result = await call_tool("get_institutional_holdings", {"manager": MANAGER})

    assert result["positions_count"] == 3


async def test_does_not_keep_a_cut_table_that_starts_like_a_table(
    call_tool: CallTool, sec: FakeSec
) -> None:
    table = document_url(Q3_2026, "table.xml")
    sec.pages = {**HOLDINGS_PAGES, table: HOLDINGS_PAGES[table][:-40]}

    with pytest.raises(ToolError, match="not a 13F information table"):
        await call_tool("get_institutional_holdings", {"manager": MANAGER})
    sec.pages = HOLDINGS_PAGES
    result = await call_tool("get_institutional_holdings", {"manager": MANAGER})

    assert result["positions_count"] == 3


async def test_fails_on_an_error_page_in_place_of_an_amendment_s_cover_and_reads_it_next_time(
    call_tool: CallTool, sec: FakeSec
) -> None:
    cover = document_url(Q1_2026_RESTATED, "primary_doc.xml")
    sec.pages = {**HOLDINGS_PAGES, cover: SEC_ERROR_PAGE}

    with pytest.raises(ToolError, match="not a 13F cover page"):
        await call_tool("get_institutional_holdings", {"manager": MANAGER, "quarter": "2026-Q1"})
    sec.pages = HOLDINGS_PAGES
    result = await call_tool(
        "get_institutional_holdings", {"manager": MANAGER, "quarter": "2026-Q1"}
    )

    assert filing(result)["accession"] == Q1_2026_RESTATED


async def test_never_answers_no_latest_report_over_filings_it_did_not_read(
    call_tool: CallTool,
) -> None:
    result = await call_tool("get_institutional_holdings", {"manager": str(BUSY_CIK)})

    assert result["reason"] == "not_searched"
    assert result["notes"] == [
        "Example Busy Holdings's filings back to 2025-04-11 hold no 13F-HR; older ones were not "
        "read. Pass a quarter to read that quarter's."
    ]
