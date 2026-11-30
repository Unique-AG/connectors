from datetime import datetime
from datetime import UTC
import gzip
import json
from pathlib import Path
import zipfile

import httpx2
import pytest

from edgar_mcp.contexts import CompanyFactsSettings
from edgar_mcp.contexts import load_company_facts_when_due
from edgar_mcp.persistence import BulkLoadState
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import open_upstream
from edgar_mcp.upstream import UpstreamSettings
from tests.offline_server import FakeCompanyFactsStore
from tests.offline_server import FakePacer
from tests.offline_server import FakeResponseCache

type ZipDate = tuple[int, int, int, int, int, int]

APPLE: dict[str, object] = {
    "cik": 320193,
    "entityName": "Apple Inc.",
    "facts": {"us-gaap": {"Assets": {}}},
}
MICROSOFT: dict[str, object] = {"cik": 789019, "entityName": "MICROSOFT CORP", "facts": {}}
# 2026-11-30 at 09:00 in New York, after the nightly recompile.
MORNING = datetime(2026, 11, 30, 14, 0, tzinfo=UTC)
# 2026-11-30 at 02:00 in New York, before it.
NIGHT = datetime(2026, 11, 30, 7, 0, tzinfo=UTC)


def write_zip(path: Path, *companies: tuple[dict[str, object], ZipDate]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for facts, date in companies:
            info = zipfile.ZipInfo(f"CIK{facts['cik']:010}.json", date_time=date)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, json.dumps(facts))
        archive.writestr("README.txt", "not a company")
    return path


def settings_for(zip_path: Path | None, download_dir: Path) -> CompanyFactsSettings:
    return CompanyFactsSettings(
        load_enabled=True,
        zip_path=zip_path,
        download_dir=download_dir,
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )


def store_of(persistence: Persistence) -> FakeCompanyFactsStore:
    store = persistence.company_facts
    assert isinstance(store, FakeCompanyFactsStore)
    return store


async def load(
    persistence: Persistence,
    settings: CompanyFactsSettings,
    *,
    now: datetime = MORNING,
    transport: httpx2.MockTransport | None = None,
) -> object:
    sec = UpstreamSettings(
        user_agent="Example Inc. admin@example.com",
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )
    async with open_upstream(
        sec,
        transport or httpx2.MockTransport(lambda _: httpx2.Response(404)),
        cache=FakeResponseCache(),
        pacer=FakePacer(),
    ) as upstream:
        return await load_company_facts_when_due(
            upstream=upstream, persistence=persistence, settings=settings, now=now
        )


async def test_stores_each_company_gzipped_as_the_sec_wrote_it(
    persistence: Persistence, tmp_path: Path
) -> None:
    zip_path = write_zip(
        tmp_path / "companyfacts.zip",
        (APPLE, (2026, 11, 6, 16, 31, 56)),
        (MICROSOFT, (2026, 10, 30, 8, 0, 0)),
    )

    await load(persistence, settings_for(zip_path, tmp_path))

    entries = store_of(persistence).entries
    assert sorted(entries) == [320193, 789019]
    apple = entries[320193]
    assert json.loads(gzip.decompress(apple.body)) == APPLE
    assert apple.entity_name == "Apple Inc."
    assert apple.zip_entry_date == datetime(2026, 11, 6, 16, 31, 56)
    assert apple.json_bytes == len(json.dumps(APPLE))


async def test_records_a_successful_load(persistence: Persistence, tmp_path: Path) -> None:
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, (2026, 11, 6, 0, 0, 0)))

    await load(persistence, settings_for(zip_path, tmp_path))

    state = store_of(persistence).state
    assert (state.companies_seen, state.companies_written, state.error) == (1, 1, None)
    assert state.succeeded_at == state.started_at == MORNING
    assert state.finished_at is not None


async def test_writes_only_the_companies_whose_entry_changed(
    persistence: Persistence, tmp_path: Path
) -> None:
    zip_path = tmp_path / "companyfacts.zip"
    write_zip(zip_path, (APPLE, (2026, 11, 6, 0, 0, 0)), (MICROSOFT, (2026, 10, 30, 0, 0, 0)))
    await load(persistence, settings_for(zip_path, tmp_path), now=NIGHT)
    write_zip(zip_path, (APPLE, (2026, 11, 29, 0, 0, 0)), (MICROSOFT, (2026, 10, 30, 0, 0, 0)))

    await load(persistence, settings_for(zip_path, tmp_path), now=MORNING)

    store = store_of(persistence)
    assert store.writes == [[320193, 789019], [320193]]
    assert (store.state.companies_seen, store.state.companies_written) == (2, 1)


async def test_loads_once_after_each_nightly_recompile(
    persistence: Persistence, tmp_path: Path
) -> None:
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, (2026, 11, 6, 0, 0, 0)))
    settings = settings_for(zip_path, tmp_path)

    first = await load(persistence, settings, now=MORNING)
    later_that_day = await load(persistence, settings, now=MORNING.replace(hour=22))

    assert first is not None
    assert later_that_day is None


async def test_waits_before_trying_a_failed_load_again(
    persistence: Persistence, tmp_path: Path
) -> None:
    store_of(persistence).state = BulkLoadState(
        started_at=MORNING.replace(hour=13, minute=30), error="UpstreamError"
    )
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, (2026, 11, 6, 0, 0, 0)))

    assert await load(persistence, settings_for(zip_path, tmp_path)) is None
    assert await load(persistence, settings_for(zip_path, tmp_path), now=MORNING.replace(hour=15))


async def test_leaves_the_load_to_the_process_holding_the_lock(
    persistence: Persistence, tmp_path: Path
) -> None:
    store_of(persistence).locked_elsewhere = True
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, (2026, 11, 6, 0, 0, 0)))

    assert await load(persistence, settings_for(zip_path, tmp_path)) is None
    assert store_of(persistence).entries == {}


async def test_downloads_the_file_and_deletes_it_once_loaded(
    persistence: Persistence, tmp_path: Path
) -> None:
    zipped = write_zip(tmp_path / "source.zip", (APPLE, (2026, 11, 6, 0, 0, 0))).read_bytes()
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    requested: list[str] = []

    def sec(request: httpx2.Request) -> httpx2.Response:
        requested.append(str(request.url))
        return httpx2.Response(
            200, content=zipped, headers={"Last-Modified": "Sun, 29 Nov 2026 06:12:00 GMT"}
        )

    await load(persistence, settings_for(None, downloads), transport=httpx2.MockTransport(sec))

    assert requested == ["https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"]
    assert list(downloads.iterdir()) == []
    state = store_of(persistence).state
    assert state.last_modified == datetime(2026, 11, 29, 6, 12, tzinfo=UTC)
    assert 320193 in store_of(persistence).entries


async def test_records_a_failed_download_and_keeps_no_partial_file(
    persistence: Persistence, tmp_path: Path
) -> None:
    failing = httpx2.MockTransport(lambda _: httpx2.Response(503))

    with pytest.raises(Exception, match="503"):
        await load(persistence, settings_for(None, tmp_path), transport=failing)

    assert list(tmp_path.iterdir()) == []
    assert store_of(persistence).state.error == "UpstreamError"


async def test_does_nothing_while_loading_is_off(persistence: Persistence, tmp_path: Path) -> None:
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, (2026, 11, 6, 0, 0, 0)))
    settings = settings_for(zip_path, tmp_path).model_copy(update={"load_enabled": False})

    assert await load(persistence, settings) is None
