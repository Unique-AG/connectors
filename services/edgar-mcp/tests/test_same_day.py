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
from edgar_mcp.upstream import UpstreamError
from tests.fake_facts import annual
from tests.fake_facts import apple_facts
from tests.fake_facts import concept
from tests.fake_facts import entry
from tests.fake_sec import current_filings_feed
from tests.fake_sec import current_filings_url
from tests.fake_sec import FakeSec
from tests.offline_server import fake_upstream_settings
from tests.offline_server import FakeCompanyFactsStore
from tests.offline_server import FakeResponseCache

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


async def test_reads_past_a_full_page_with_a_malformed_entry(
    upstream: Upstream, sec: FakeSec
) -> None:
    others = [
        ("10-Q", 1_000_000 + n, f"0001000000-26-{n:06}", "2026-11-30T09:00:00-05:00")
        for n in range(100)
    ]
    feed = current_filings_feed(*others).replace(b"accession-number=", b"filing=", 1)
    sec.pages[current_filings_url("10-Q")] = feed
    sec.pages[current_filings_url("10-Q", start=100)] = current_filings_feed(
        ("10-Q", 320193, "0000320193-26-000040", "2026-11-30T08:00:00-05:00")
    )
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert recent.filed_after(320193, NIGHTLY) is not None


async def test_ends_the_feed_at_a_page_that_is_no_feed(upstream: Upstream, sec: FakeSec) -> None:
    others = [
        ("10-Q", 1_000_000 + n, f"0001000000-26-{n:06}", "2026-11-30T09:00:00-05:00")
        for n in range(100)
    ]
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(*others)
    sec.pages[current_filings_url("10-Q", start=100)] = b"<html>No more filings</html>"
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert recent.filed_after(1_000_042, NIGHTLY) is not None


async def test_reads_the_feed_again_after_a_first_page_that_is_no_feed(
    upstream: Upstream, sec: FakeSec
) -> None:
    sec.pages[current_filings_url("10-K")] = b"<html>Try again later</html>"
    recent = contexts.RecentFilers()
    with pytest.raises(UpstreamError):
        await recent.poll(upstream=upstream, since=NIGHTLY)
    sec.pages[current_filings_url("10-K")] = current_filings_feed(AMENDMENT)

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert recent.filed_after(320193, NIGHTLY) is not None


async def test_skips_a_feed_entry_whose_time_does_not_parse(
    upstream: Upstream, sec: FakeSec
) -> None:
    sec.pages[current_filings_url("10-K")] = current_filings_feed(
        ("10-K", 1_000_001, "0001000001-26-000001", "30 Nov 2026 06:00"),
        ("10-K", 1_000_002, "0001000002-26-000001", "2026-11-30T06:00:00"),
        AMENDMENT,
    )
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert recent.filed_after(1_000_001, NIGHTLY) is None
    assert recent.filed_after(1_000_002, NIGHTLY) is None
    assert recent.filed_after(320193, NIGHTLY) is not None


async def test_leaves_out_a_form_the_feed_was_not_asked_for(
    upstream: Upstream, sec: FakeSec
) -> None:
    sec.pages[current_filings_url("10-K")] = current_filings_feed(
        ("8-K", 320193, "0000320193-26-000050", "2026-11-30T16:30:00-05:00")
    )
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert recent.filed_after(320193, NIGHTLY) is None


def ten_qs(first: int, count: int, accepted: str) -> list[tuple[str, int, str, str]]:
    return [
        ("10-Q", 1_000_000 + n, f"0001000000-26-{n:06}", accepted)
        for n in range(first, first + count)
    ]


def forget_cached_feeds(persistence: Persistence) -> None:
    cache = persistence.response_cache
    assert isinstance(cache, FakeResponseCache)
    cache.responses.clear()


async def test_a_later_poll_reads_back_only_to_the_newest_filing_the_last_one_held(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    newest = ten_qs(0, 1, "2026-11-30T09:00:00-05:00")
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(
        *newest, *ten_qs(1, 99, "2026-11-30T08:30:00-05:00")
    )
    sec.pages[current_filings_url("10-Q", start=100)] = current_filings_feed(
        *ten_qs(100, 50, "2026-11-30T08:00:00-05:00")
    )
    recent = contexts.RecentFilers()
    await recent.poll(upstream=upstream, since=NIGHTLY)
    forget_cached_feeds(persistence)
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(
        ("10-Q", 320193, "0000320193-26-000040", "2026-11-30T10:00:00-05:00"),
        *newest,
        *ten_qs(1, 98, "2026-11-30T08:30:00-05:00"),
    )
    sec.requests.clear()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert recent.filed_after(320193, NIGHTLY) is not None
    assert recent.filed_after(1_000_120, NIGHTLY) is not None
    assert current_filings_url("10-Q", start=100) not in sec.urls()


async def test_the_first_poll_stops_at_its_page_limit(upstream: Upstream, sec: FakeSec) -> None:
    for page in range(25):
        sec.pages[current_filings_url("10-Q", start=page * 100)] = current_filings_feed(
            *ten_qs(page * 100, 100, "2026-11-30T09:00:00-05:00")
        )
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert current_filings_url("10-Q", start=1900) in sec.urls()
    assert current_filings_url("10-Q", start=2000) not in sec.urls()


async def test_keeps_a_filing_that_left_the_feed(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    recent = await recent_filers(upstream, sec, AMENDMENT)
    forget_cached_feeds(persistence)
    sec.pages[current_filings_url("10-K")] = current_filings_feed()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert recent.filed_after(320193, NIGHTLY) is not None


async def test_drops_a_filing_from_before_a_later_cutoff(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    recent = await recent_filers(upstream, sec, AMENDMENT)
    forget_cached_feeds(persistence)

    await recent.poll(upstream=upstream, since=datetime(2026, 12, 1, tzinfo=UTC))

    assert recent.filed_after(320193, NIGHTLY) is None
