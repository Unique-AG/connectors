from collections.abc import AsyncGenerator
from datetime import datetime
from datetime import timedelta
from datetime import UTC

import httpx2
from pydantic import ValidationError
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
from tests.fake_facts import fact
from tests.fake_facts import LATER_TEN_KS
from tests.fake_sec import current_filings_feed
from tests.fake_sec import current_filings_url
from tests.fake_sec import FakeSec
from tests.offline_server import fake_upstream_settings
from tests.offline_server import FakeCompanyFactsStore
from tests.offline_server import FakeResponseCache

NIGHTLY = datetime(2026, 11, 28, 6, 12, tzinfo=UTC)
# As the server polls: back to three days before the nightly file.
CUTOFF = NIGHTLY - timedelta(days=3)
LIVE_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
TEN_K = ("10-K", 320193, "0000320193-26-000032", "2026-11-30T16:30:00-05:00")
AMENDMENT = ("10-K/A", 320193, "0000320193-26-000031", "2026-11-30T06:15:58-05:00")
# Apple's 10-K that the nightly file holds, and the 10-K/A it doesn't.
# Accepted between the poll's cutoff and the nightly file, so the poll keeps it.
HELD = ("10-K", 320193, "0000320193-26-000026", "2026-11-27T16:30:12-05:00")


def restated(*restatements: tuple[str, float]) -> dict[str, object]:
    """Apple's facts with fiscal 2026 diluted EPS restated by each (accession, EPS), in order."""
    return apple_facts(
        EarningsPerShareDiluted=concept(
            "Earnings Per Share, Diluted",
            "USD/shares",
            annual(
                {"2024-09-28": 6.08, "2025-09-27": 7.46, "2026-09-26": 8.95},
                reported_in=LATER_TEN_KS,
            )
            + [
                fact("2026-09-26", eps, accession, start="2025-09-28", filed=f"2026-12-{day:02}")
                for day, (accession, eps) in enumerate(restatements, start=1)
            ],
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
    await recent.poll(upstream=upstream, since=CUTOFF)
    return recent


def accessions(recent: contexts.RecentFilers, cik: int) -> list[str]:
    return [filing.accession for filing in recent.filings(cik)]


def forget_cached_feeds(persistence: Persistence) -> None:
    cache = persistence.response_cache
    assert isinstance(cache, FakeResponseCache)
    for url in [url for url in cache.responses if "action=getcurrent" in url]:
        del cache.responses[url]


async def eps(
    upstream: Upstream,
    persistence: Persistence,
    recent: contexts.RecentFilers,
    *,
    company: str = "AAPL",
) -> contexts.GetFinancialsResult:
    return await contexts.get_financials(
        upstream=upstream,
        persistence=persistence,
        recent=recent,
        companies=[company],
        metrics=["eps_diluted"],
        statement=None,
        period_type=contexts.PeriodType.ANNUAL,
        periods=1,
    )


async def test_answers_from_live_facts_for_a_filing_the_nightly_file_lacks(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    sec.answers[LIVE_URL] = lambda: restated((TEN_K[2], 9.01))
    recent = await recent_filers(upstream, sec, TEN_K)

    result = await eps(upstream, persistence, recent)

    assert [(value.value, value.accession) for value in result.values] == [(9.01, TEN_K[2])]
    apple = result.companies[0]
    assert apple.as_of is not None and apple.as_of > NIGHTLY
    assert (
        "Apple Inc. filed a 10-K at 2026-11-30T16:30:00-05:00 that the nightly file lacks: its "
        f"figures were read live from the SEC at {apple.as_of.isoformat()}."
    ) in result.notes


async def test_makes_no_live_request_for_a_filing_the_nightly_file_holds(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    recent = await recent_filers(upstream, sec, HELD)
    assert accessions(recent, 320193) == [HELD[2]]

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [8.95]
    assert result.companies[0].as_of == NIGHTLY
    assert LIVE_URL not in sec.urls()


async def test_reads_live_a_filing_from_before_the_nightly_file_that_it_lacks(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    earlier = ("10-K", 320193, TEN_K[2], "2026-11-27T16:37:54-05:00")
    sec.answers[LIVE_URL] = lambda: restated((TEN_K[2], 9.01))
    recent = await recent_filers(upstream, sec, earlier)

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [9.01]


async def test_answers_from_the_nightly_file_when_the_live_facts_lack_the_filing(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    sec.answers[LIVE_URL] = apple_facts
    recent = await recent_filers(upstream, sec, TEN_K)

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [8.95]
    assert result.companies[0].as_of == NIGHTLY
    assert (
        "Apple Inc. filed a 10-K at 2026-11-30T16:30:00-05:00 that the SEC's company facts don't "
        "include, in the nightly file or live: its figures are as of the nightly file of "
        "2026-11-28."
    ) in result.notes


async def test_asks_for_the_live_facts_again_while_they_lack_the_filing(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    sec.answers[LIVE_URL] = apple_facts
    recent = await recent_filers(upstream, sec, TEN_K)
    await eps(upstream, persistence, recent)
    sec.answers[LIVE_URL] = lambda: restated((TEN_K[2], 9.01))

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [9.01]


async def test_reads_cached_live_facts_again_for_a_filing_made_since(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    sec.answers[LIVE_URL] = lambda: restated((TEN_K[2], 9.01))
    recent = await recent_filers(upstream, sec, TEN_K)
    await eps(upstream, persistence, recent)
    later = ("10-K", 320193, "0000320193-26-000033", "2026-11-30T18:00:00-05:00")
    sec.pages[current_filings_url("10-K")] = current_filings_feed(later, TEN_K)
    forget_cached_feeds(persistence)
    await recent.poll(upstream=upstream, since=CUTOFF)
    sec.answers[LIVE_URL] = lambda: restated((TEN_K[2], 9.01), (later[2], 9.05))

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [9.05]


async def test_reads_cached_live_facts_again_for_an_amendment_accepted_since(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    sec.answers[LIVE_URL] = lambda: restated((TEN_K[2], 9.01))
    recent = await recent_filers(upstream, sec, TEN_K)
    await eps(upstream, persistence, recent)
    cache = persistence.response_cache
    assert isinstance(cache, FakeResponseCache)
    # Fetched at 17:00 New York time, after the 10-K and before the amendment.
    cache.responses[LIVE_URL] = cache.responses[LIVE_URL].model_copy(
        update={"fetched_at": datetime(2026, 11, 30, 22, 0, tzinfo=UTC)}
    )
    amended = ("10-K/A", 320193, "0000320193-26-000034", "2026-11-30T18:00:00-05:00")
    sec.pages[current_filings_url("10-K")] = current_filings_feed(amended, TEN_K)
    forget_cached_feeds(persistence)
    await recent.poll(upstream=upstream, since=CUTOFF)
    sec.answers[LIVE_URL] = lambda: restated((TEN_K[2], 9.01), (amended[2], 9.07))

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [9.07]


async def test_answers_live_without_an_amendment_that_adds_no_figures(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    sec.answers[LIVE_URL] = apple_facts
    recent = await recent_filers(upstream, sec, AMENDMENT)

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [8.95]
    as_of = result.companies[0].as_of
    assert as_of is not None and as_of > NIGHTLY
    assert (
        "The SEC's live figures hold nothing from Apple Inc.'s 10-K/A at "
        "2026-11-30T06:15:58-05:00: an amendment that changes no figures adds none."
    ) in result.notes


@pytest.mark.parametrize(
    "body",
    [
        {"facts": ["not", "a", "taxonomy"]},
        {"cik": 320193, "entityName": "Apple Inc."},
        {"cik": 320193, "entityName": "Apple Inc.", "facts": {"us-gaap": {}}},
    ],
    ids=["not_parsing", "without_facts", "with_empty_taxonomies"],
)
async def test_answers_from_the_nightly_file_when_the_live_facts_do_not_parse(
    upstream: Upstream, persistence: Persistence, sec: FakeSec, *, body: dict[str, object]
) -> None:
    sec.answers[LIVE_URL] = lambda: body
    recent = await recent_filers(upstream, sec, AMENDMENT)

    result = await eps(upstream, persistence, recent)

    assert [value.value for value in result.values] == [8.95]
    assert result.companies[0].as_of == NIGHTLY
    assert (
        "Apple Inc. filed a 10-K/A at 2026-11-30T06:15:58-05:00 that the nightly file lacks, and "
        "the SEC's live figures couldn't be read: its figures are as of the nightly file of "
        "2026-11-28."
    ) in result.notes


async def test_says_the_live_figures_of_a_company_without_nightly_figures_could_not_be_read(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    first = ("10-K", 1_000_001, "0001000001-26-000001", "2026-11-30T16:05:00-05:00")
    sec.answers["https://data.sec.gov/api/xbrl/companyfacts/CIK0001000001.json"] = lambda: {
        "cik": 1000001,
        "facts": {"us-gaap": {"Revenues": {"units": {"USD": [{"accn": first[2]}]}}}},
    }
    recent = await recent_filers(upstream, sec, first)

    result = await eps(upstream, persistence, recent, company="1000001")

    assert [missing.reason for missing in result.missing] == ["not_in_company_facts"]
    assert result.missing[0].message == (
        "CIK 1000001 filed a 10-K at 2026-11-30T16:05:00-05:00, the nightly file has none of its "
        "figures, and the SEC's live figures couldn't be read. Try again shortly, or get_filing "
        "reads the filing itself."
    )
    assert result.companies[0].as_of == NIGHTLY


async def test_says_the_sec_lacks_the_filing_of_a_company_whose_earlier_facts_it_has(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    first = ("10-K", 1_000_001, "0001000001-26-000001", "2026-11-30T16:05:00-05:00")
    earlier = fact("2025-12-31", 1.0, "0001000001-26-000000", start="2025-01-01")
    sec.answers["https://data.sec.gov/api/xbrl/companyfacts/CIK0001000001.json"] = lambda: {
        "cik": 1000001,
        "facts": {"us-gaap": {"Revenues": concept("Revenues", "USD", [earlier])}},
    }
    recent = await recent_filers(upstream, sec, first)

    result = await eps(upstream, persistence, recent, company="1000001")

    assert [missing.reason for missing in result.missing] == ["not_in_company_facts"]
    assert result.missing[0].message == (
        "CIK 1000001 filed a 10-K at 2026-11-30T16:05:00-05:00, which the SEC's company facts "
        "don't include yet, and the nightly file has none of its figures. Try again later, or "
        "get_filing reads the filing itself."
    )


async def test_says_the_sec_has_no_figures_of_a_company_whose_first_filing_it_lacks(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    first = ("10-K", 1_000_001, "0001000001-26-000001", "2026-11-30T16:05:00-05:00")
    recent = await recent_filers(upstream, sec, first)

    result = await eps(upstream, persistence, recent, company="1000001")

    assert [missing.reason for missing in result.missing] == ["not_in_company_facts"]
    assert result.missing[0].message == (
        "CIK 1000001 filed a 10-K at 2026-11-30T16:05:00-05:00, and the SEC's company facts "
        "hold none of its figures, from that filing or before. get_filing reads the filing itself."
    )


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

    assert accessions(recent, 320193)
    assert accessions(recent, 1_000_042)
    assert current_filings_url("10-K", start=100) not in sec.urls()


async def test_skips_a_feed_entry_without_an_accession(upstream: Upstream, sec: FakeSec) -> None:
    feed = current_filings_feed(AMENDMENT).replace(b"accession-number=", b"filing=")
    sec.pages[current_filings_url("10-K")] = feed
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert not accessions(recent, 320193)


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

    assert accessions(recent, 320193)


async def test_ends_the_feed_at_a_page_that_is_no_feed(upstream: Upstream, sec: FakeSec) -> None:
    others = [
        ("10-Q", 1_000_000 + n, f"0001000000-26-{n:06}", "2026-11-30T09:00:00-05:00")
        for n in range(100)
    ]
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(*others)
    sec.pages[current_filings_url("10-Q", start=100)] = b"<html>No more filings</html>"
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert accessions(recent, 1_000_042)


async def test_reads_the_feed_again_after_a_first_page_that_is_no_feed(
    upstream: Upstream, sec: FakeSec
) -> None:
    sec.pages[current_filings_url("10-K")] = b"<html>Try again later</html>"
    recent = contexts.RecentFilers()
    with pytest.raises(UpstreamError):
        await recent.poll(upstream=upstream, since=NIGHTLY)
    sec.pages[current_filings_url("10-K")] = current_filings_feed(AMENDMENT)

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert accessions(recent, 320193)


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

    assert not accessions(recent, 1_000_001)
    assert not accessions(recent, 1_000_002)
    assert accessions(recent, 320193)


async def test_leaves_out_a_form_the_feed_was_not_asked_for(
    upstream: Upstream, sec: FakeSec
) -> None:
    sec.pages[current_filings_url("10-K")] = current_filings_feed(
        ("8-K", 320193, "0000320193-26-000050", "2026-11-30T16:30:00-05:00")
    )
    recent = contexts.RecentFilers()

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert not accessions(recent, 320193)


def ten_qs(first: int, count: int, accepted: str) -> list[tuple[str, int, str, str]]:
    return [
        ("10-Q", 1_000_000 + n, f"0001000000-26-{n:06}", accepted)
        for n in range(first, first + count)
    ]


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

    assert accessions(recent, 320193)
    assert accessions(recent, 1_000_120)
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

    assert accessions(recent, 320193)


async def test_drops_a_filing_from_before_a_later_cutoff(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    recent = await recent_filers(upstream, sec, AMENDMENT)
    forget_cached_feeds(persistence)

    await recent.poll(upstream=upstream, since=datetime(2026, 12, 1, tzinfo=UTC))

    assert not accessions(recent, 320193)


def eight_ks(first: int, accepted: str) -> list[tuple[str, int, str, str]]:
    return [
        ("8-K", 2_000_000 + n, f"0002000000-26-{n:06}", accepted) for n in range(first, first + 100)
    ]


async def test_a_later_poll_stops_at_the_last_poll_on_pages_without_the_form(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(
        *ten_qs(0, 1, "2026-11-30T09:00:00-05:00")
    )
    recent = contexts.RecentFilers()
    await recent.poll(upstream=upstream, since=NIGHTLY)
    forget_cached_feeds(persistence)
    for page, accepted in enumerate(["10:00", "08:00", "07:00"]):
        sec.pages[current_filings_url("10-Q", start=page * 100)] = current_filings_feed(
            *eight_ks(page * 100, f"2026-11-30T{accepted}:00-05:00")
        )

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert current_filings_url("10-Q", start=100) in sec.urls()
    assert current_filings_url("10-Q", start=200) not in sec.urls()


async def test_a_later_poll_stops_at_a_page_that_ends_on_the_last_poll_s_newest_filing(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    newest = ten_qs(0, 1, "2026-11-30T09:00:00-05:00")
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(*newest)
    recent = contexts.RecentFilers()
    await recent.poll(upstream=upstream, since=NIGHTLY)
    forget_cached_feeds(persistence)
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(
        *ten_qs(1, 99, "2026-11-30T10:00:00-05:00"), *newest
    )

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert accessions(recent, 1_000_099)
    assert current_filings_url("10-Q", start=100) not in sec.urls()


async def test_a_later_poll_reads_back_again_past_a_page_that_failed(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    newest = ten_qs(0, 1, "2026-11-30T09:00:00-05:00")
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(*newest)
    recent = contexts.RecentFilers()
    await recent.poll(upstream=upstream, since=NIGHTLY)
    forget_cached_feeds(persistence)
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(
        *ten_qs(1, 100, "2026-11-30T11:00:00-05:00")
    )
    sec.pages[current_filings_url("10-Q", start=100)] = b"<html>Try again later</html>"
    await recent.poll(upstream=upstream, since=NIGHTLY)
    forget_cached_feeds(persistence)
    sec.pages[current_filings_url("10-Q")] = current_filings_feed(
        *ten_qs(1, 100, "2026-11-30T11:00:00-05:00")
    )
    sec.pages[current_filings_url("10-Q", start=100)] = current_filings_feed(
        ("10-Q", 320193, "0000320193-26-000040", "2026-11-30T10:00:00-05:00"), *newest
    )

    await recent.poll(upstream=upstream, since=NIGHTLY)

    assert accessions(recent, 320193)


async def test_a_poll_never_reads_a_page_an_earlier_poll_cached(
    upstream: Upstream, persistence: Persistence, sec: FakeSec
) -> None:
    await recent_filers(upstream, sec, AMENDMENT)
    cache = persistence.response_cache
    assert isinstance(cache, FakeResponseCache)
    _, kept_seconds = cache.ttls[current_filings_url("10-K")]

    with pytest.raises(ValidationError):
        contexts.CompanyFactsSettings(same_day_poll_seconds=kept_seconds - 1, _env_file=None)  # pyright: ignore[reportCallIssue]
    shortest = contexts.CompanyFactsSettings(same_day_poll_seconds=kept_seconds, _env_file=None)  # pyright: ignore[reportCallIssue]
    assert shortest.same_day_poll_seconds == kept_seconds
