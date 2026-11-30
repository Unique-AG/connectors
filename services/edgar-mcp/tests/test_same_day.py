from collections.abc import AsyncGenerator
from datetime import datetime
from datetime import UTC

import httpx2
import pytest

from edgar_mcp import contexts
from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import open_upstream
from edgar_mcp.upstream import Upstream
from tests.fake_facts import annual
from tests.fake_facts import apple_facts
from tests.fake_facts import concept
from tests.fake_facts import entry
from tests.fake_sec import current_filings_feed
from tests.fake_sec import current_filings_url
from tests.fake_sec import FakeSec
from tests.offline_server import fake_upstream_settings
from tests.offline_server import FakeCompanyFactsStore

NIGHTLY = datetime(2026, 11, 28, 6, 12, tzinfo=UTC)
LIVE_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
AMENDMENT = ("10-K/A", 320193, "0000320193-26-000031", "2026-11-30T06:15:58-05:00")
# Apple's 10-K/A as the live facts hold it: diluted EPS restated to 9.01.
LIVE_FACTS = apple_facts(
    EarningsPerShareDiluted=concept(
        "Earnings Per Share, Diluted",
        "USD/shares",
        annual({"2026-09-26": 9.01}, reported_in=["2026-09-26"]),
    )
)


@pytest.fixture(autouse=True)
def loaded(persistence: Persistence) -> None:
    store = persistence.company_facts
    assert isinstance(store, FakeCompanyFactsStore)
    store.entries = {320193: entry(320193, apple_facts())}
    store.load = CompanyFactsLoad(loaded_file_modified_at=NIGHTLY)


@pytest.fixture
async def upstream(
    persistence: Persistence, upstream_transport: httpx2.MockTransport
) -> AsyncGenerator[Upstream]:
    async with open_upstream(
        fake_upstream_settings(),
        upstream_transport,
        cache=persistence.response_cache,
        pacer=persistence.pacer,
    ) as client:
        yield client


async def recent_filers(
    upstream: Upstream, sec: FakeSec, *filings: tuple[str, int, str, str]
) -> contexts.RecentFilers:
    sec.pages[current_filings_url("10-K")] = current_filings_feed(*filings)
    recent = contexts.RecentFilers()
    await recent.poll(upstream=upstream, since=NIGHTLY)
    return recent


async def eps(
    upstream: Upstream, persistence: Persistence, recent: contexts.RecentFilers
) -> contexts.GetFinancialsResult:
    return await contexts.get_financials(
        upstream=upstream,
        persistence=persistence,
        recent=recent,
        companies=["AAPL"],
        metrics=["eps_diluted"],
        statement=None,
        period_type=contexts.PeriodType.ANNUAL,
        periods=1,
    )


async def test_answers_from_live_facts_for_a_company_that_filed_after_the_nightly_file(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    sec.answers[LIVE_URL] = lambda: LIVE_FACTS
    recent = await recent_filers(upstream, sec, AMENDMENT)

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [9.01]
    apple = result.companies[0]
    assert apple.as_of is not None and apple.as_of > NIGHTLY
    assert (
        "Apple Inc. filed a 10-K/A at 2026-11-30T06:15:58-05:00, after the SEC's nightly file"
    ) in " ".join(result.notes)


async def test_answers_from_the_nightly_file_for_a_filing_it_already_holds(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    recent = await recent_filers(
        upstream, sec, ("10-K", 320193, "0000320193-26-000026", "2026-11-03T16:30:12-05:00")
    )

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [8.95]
    assert result.companies[0].as_of == NIGHTLY
    assert LIVE_URL not in sec.urls()


async def test_answers_from_the_nightly_file_when_the_sec_gives_no_live_facts(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    recent = await recent_filers(upstream, sec, AMENDMENT)

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [8.95]
    assert LIVE_URL in sec.urls()
    assert "the SEC did not give its live figures" in " ".join(result.notes)


async def test_reads_the_next_page_of_a_full_feed(upstream: Upstream, sec: FakeSec) -> None:
    others = [
        ("10-Q", 1_000_000 + n, f"0001000000-26-{n:06}", "2026-11-30T09:00:00-05:00")
        for n in range(100)
    ]
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(*others)
    sec.pages[current_filings_url("10-Q", start=100)] = current_filings_feed(
        ("10-Q", 320193, "0000320193-26-000040", "2026-11-30T08:00:00-05:00")
    )
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert recent.filed_after(320193, NIGHTLY) is not None
    assert recent.filed_after(1_000_042, NIGHTLY) is not None
    assert current_filings_url("10-K", start=100) not in sec.urls()


async def test_skips_a_feed_entry_without_an_accession(upstream: Upstream, sec: FakeSec) -> None:
    feed = current_filings_feed(AMENDMENT).replace(b"accession-number=", b"filing=")
    sec.pages[current_filings_url("10-K")] = feed
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert recent.filed_after(320193, NIGHTLY) is None
