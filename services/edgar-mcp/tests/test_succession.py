from datetime import datetime
from datetime import UTC

import pytest

from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import Persistence
from tests.conftest import CallTool
from tests.fake_facts import apple_facts
from tests.fake_facts import entry
from tests.fake_sec import FakeSec
from tests.offline_server import FakeCompanyFactsStore

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK0000320193.json"
SUCCESSION = (
    "0001193125-26-291990",
    "2026-07-01",
    "2026-07-01",
    "8-K12B",
    "2.01,3.03",
    "holdco-8k12b.htm",
    "8-K12B",
)
QUARTER_AFTER = ("0000320193-26-000031", "2026-08-03", "2026-06-30", "10-Q", "", "q.htm", "10-Q")
QUARTER_BEFORE = ("0000320193-26-000012", "2026-05-01", "2026-03-31", "10-Q", "", "q.htm", "10-Q")
SUCCESSION_URL = (
    "https://www.sec.gov/Archives/edgar/data/320193/000119312526291990/"
    "0001193125-26-291990-index.htm"
)


@pytest.fixture(autouse=True)
def loaded(persistence: Persistence) -> None:
    store = persistence.company_facts
    assert isinstance(store, FakeCompanyFactsStore)
    store.entries = {320193: entry(320193, apple_facts())}
    store.load = CompanyFactsLoad(loaded_file_modified_at=datetime(2026, 11, 28, 6, 12, tzinfo=UTC))


def notes(result: dict[str, object]) -> str:
    return str(result["notes"])


async def test_list_filings_says_a_new_registrant_by_succession_has_its_history_elsewhere(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple([QUARTER_AFTER, SUCCESSION])

    result = await call_tool("list_filings", {"company": "AAPL"})

    assert (
        f"Apple Inc. filed Form 8-K12B on 2026-07-01 ({SUCCESSION_URL}), reporting that it "
        "succeeded an earlier company as issuer. Filings and figures from before the succession "
        "may be under the earlier company's own CIK"
    ) in notes(result)
    assert "find_company finds it by name" in notes(result)


async def test_list_filings_says_nothing_of_a_succession_that_kept_the_cik(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple([QUARTER_AFTER, SUCCESSION, QUARTER_BEFORE])

    result = await call_tool("list_filings", {"company": "AAPL"})

    assert "succeeded an earlier company" not in notes(result)


async def test_list_filings_says_nothing_of_a_company_with_older_pages(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple([QUARTER_AFTER, SUCCESSION], older=[[QUARTER_BEFORE]])

    result = await call_tool("list_filings", {"company": "AAPL", "since": "2026-01-01"})

    assert "succeeded an earlier company" not in notes(result)


async def test_get_financials_names_the_succession_when_periods_are_short(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple([QUARTER_AFTER, SUCCESSION])

    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "metrics": ["revenue"], "periods": 20}
    )

    assert f"Form 8-K12B on 2026-07-01 ({SUCCESSION_URL})" in notes(result)


async def test_get_financials_reads_no_filings_when_every_period_is_there(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple([QUARTER_AFTER, SUCCESSION])

    result = await call_tool(
        "get_financials", {"companies": ["AAPL"], "metrics": ["revenue"], "periods": 1}
    )

    assert "succeeded an earlier company" not in notes(result)
    assert SUBMISSIONS_URL not in sec.urls()
