from datetime import date
from typing import override

from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import GetBeneficialOwnersResult
from tests.conftest import CallTool
from tests.fake_holders import APPLE_WITH_HOLDERS
from tests.fake_holders import HOLDER_PAGES
from tests.fake_sec import apple_submissions
from tests.fake_sec import FakeSec


@pytest.fixture(autouse=True)
def holders(sec: FakeSec) -> None:
    sec.answers["https://data.sec.gov/submissions/CIK0000320193.json"] = lambda: apple_submissions(
        APPLE_WITH_HOLDERS
    )
    sec.pages |= HOLDER_PAGES


async def read(call_tool: CallTool, **arguments: object) -> GetBeneficialOwnersResult:
    result = await call_tool("get_beneficial_owners", {"company": "AAPL", **arguments})
    return GetBeneficialOwnersResult.model_validate(result)


async def test_lists_each_holders_latest_stake_largest_first(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2025-01-01")

    assert [
        (owner.holder, owner.holder_cik, owner.form, owner.percent_of_class)
        for owner in result.holders
    ] == [
        ("Example Capital Management", 9100001, "SCHEDULE 13G", 7.48),
        ("Example Activist LP", 9100003, "SCHEDULE 13D", 5.2),
        ("Example Group", 9100002, "SCHEDULE 13G/A", 0),
    ]
    first = result.holders[0]
    assert first.title == "Example Capital Management in Apple Inc., SCHEDULE 13G filed 2026-04-29"
    assert (first.shares, str(first.event_date), first.structured) == (
        1099168953,
        "2026-03-31",
        True,
    )
    assert first.url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000910000126000010/"
        "xslSCHEDULE_13G_X02/primary_doc.xml"
    )
    assert "gone below the threshold" in str(result.notes)


async def test_leaves_out_filings_where_the_company_is_the_holder(
    call_tool: CallTool, sec: FakeSec
) -> None:
    result = await read(call_tool, since="2025-01-01")

    assert result.filings_read == 5
    assert "2 filings report Apple Inc. as the holder of another company's stock" in str(
        result.notes
    )
    assert not any("000032019326000050" in url for url in sec.urls())


async def test_lists_a_free_text_filing_by_its_filer_without_a_stake(
    call_tool: CallTool,
) -> None:
    result = await read(call_tool, since="2024-01-01")

    free_text = result.holders[-1]
    assert (free_text.holder, free_text.holder_cik, free_text.structured) == (
        "EXAMPLE HOLDINGS INC",
        9100004,
        False,
    )
    assert free_text.percent_of_class is None
    assert "read its stake with get_filing" in str(result.notes)


async def test_reads_the_last_two_years_unless_told_otherwise(
    call_tool: CallTool, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Day(date):
        @classmethod
        @override
        def today(cls) -> date:
            return date(2026, 12, 1)

    monkeypatch.setattr("edgar_mcp.mcp.tools.get_beneficial_owners.date", Day)

    result = await read(call_tool, limit=1)

    assert [owner.holder for owner in result.holders] == ["Example Capital Management"]
    assert "2 more holders are not listed" in str(result.notes)


async def test_counts_a_body_that_is_not_a_schedule_as_unread_without_keeping_it(
    call_tool: CallTool, sec: FakeSec
) -> None:
    url, schedule = next(
        (url, body) for url, body in HOLDER_PAGES.items() if "000910000126000010" in url
    )
    sec.pages[url] = b"<html>Try again later</html>"

    busy = await read(call_tool, since="2026-04-01")
    sec.pages[url] = schedule
    fixed = await read(call_tool, since="2026-04-01")

    assert busy.holders == []
    assert "1 of the filings read could not be read on sec.gov" in str(busy.notes)
    assert [owner.holder for owner in fixed.holders] == ["Example Capital Management"]


async def test_answers_a_company_without_holders_with_a_reason(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2026-05-01")

    assert result.holders == []
    assert result.reason == "no_matching_filings"


async def test_points_an_unknown_company_to_find_company(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="find_company"):
        await call_tool("get_beneficial_owners", {"company": "XYZQ"})
