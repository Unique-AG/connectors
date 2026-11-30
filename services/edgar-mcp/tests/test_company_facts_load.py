import asyncio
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
from edgar_mcp.persistence import CompanyFactsLoad
from edgar_mcp.persistence import CompletedLoad
from edgar_mcp.persistence import Persistence
from edgar_mcp.shared import RequestPacer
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
NVIDIA: dict[str, object] = {"cik": 1045810, "entityName": "NVIDIA CORP", "facts": {}}
NOVEMBER_6: ZipDate = (2026, 11, 6, 16, 31, 56)
OCTOBER_30: ZipDate = (2026, 10, 30, 8, 0, 0)
# 2026-11-30 at 09:00 in New York, after the nightly recompile.
MORNING = datetime(2026, 11, 30, 14, 0, tzinfo=UTC)
# 2026-11-30 at 02:00 in New York, before it.
NIGHT = datetime(2026, 11, 30, 7, 0, tzinfo=UTC)
ZIP_URL = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"


def write_zip(
    path: Path,
    *companies: tuple[dict[str, object], ZipDate],
    compression: int = zipfile.ZIP_DEFLATED,
) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for facts, date in companies:
            info = zipfile.ZipInfo(f"CIK{facts['cik']:010}.json", date_time=date)
            info.compress_type = compression
            archive.writestr(info, json.dumps(facts))
        archive.writestr("README.txt", "not a company")
    return path


def corrupt_first_crc(path: Path) -> None:
    """Changes the CRC-32 the ZIP's directory gives for its first entry."""
    data = bytearray(path.read_bytes())
    directory = data.index(b"PK\x01\x02")
    data[directory + 16] ^= 0xFF
    path.write_bytes(bytes(data))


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
    pacer: RequestPacer | None = None,
) -> CompletedLoad | None:
    sec = UpstreamSettings(
        user_agent="Example Inc. admin@example.com",
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )
    async with open_upstream(
        sec,
        transport or httpx2.MockTransport(lambda _: httpx2.Response(404)),
        cache=FakeResponseCache(),
        pacer=pacer or FakePacer(),
    ) as upstream:
        return await load_company_facts_when_due(
            upstream=upstream, persistence=persistence, settings=settings, now=now
        )


async def test_stores_each_company_gzipped_as_the_sec_wrote_it(
    persistence: Persistence, tmp_path: Path
) -> None:
    zip_path = write_zip(
        tmp_path / "companyfacts.zip", (APPLE, NOVEMBER_6), (MICROSOFT, OCTOBER_30)
    )

    await load(persistence, settings_for(zip_path, tmp_path))

    entries = store_of(persistence).entries
    assert sorted(entries) == [320193, 789019]
    apple = entries[320193]
    assert json.loads(gzip.decompress(apple.body)) == APPLE
    assert apple.entity_name == "Apple Inc."
    assert apple.zip_entry_date == datetime(*NOVEMBER_6)
    assert apple.json_bytes == len(json.dumps(APPLE))


async def test_stores_an_uncompressed_entry_gzipped(
    persistence: Persistence, tmp_path: Path
) -> None:
    zip_path = write_zip(
        tmp_path / "companyfacts.zip", (APPLE, NOVEMBER_6), compression=zipfile.ZIP_STORED
    )

    await load(persistence, settings_for(zip_path, tmp_path))

    apple = store_of(persistence).entries[320193]
    assert json.loads(gzip.decompress(apple.body)) == APPLE
    assert apple.entity_name == "Apple Inc."


async def test_reads_a_name_written_after_the_facts(
    persistence: Persistence, tmp_path: Path
) -> None:
    late_name: dict[str, object] = {
        "cik": 320193,
        "facts": {"padding": "x" * 10_000},
        "entityName": "Apple Inc.",
    }
    zip_path = write_zip(tmp_path / "companyfacts.zip", (late_name, NOVEMBER_6))

    await load(persistence, settings_for(zip_path, tmp_path))

    assert store_of(persistence).entries[320193].entity_name == "Apple Inc."


async def test_writes_every_company_however_small_the_chunks(
    persistence: Persistence, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("edgar_mcp.contexts.company_facts.load_company_facts._CHUNK_BYTES", 1)
    zip_path = write_zip(
        tmp_path / "companyfacts.zip",
        (APPLE, NOVEMBER_6),
        (MICROSOFT, OCTOBER_30),
        (NVIDIA, OCTOBER_30),
    )

    result = await load(persistence, settings_for(zip_path, tmp_path))

    assert sorted(store_of(persistence).entries) == [320193, 789019, 1045810]
    assert result is not None
    assert result.companies_changed == 3


async def test_records_a_successful_load(persistence: Persistence, tmp_path: Path) -> None:
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, NOVEMBER_6))

    await load(persistence, settings_for(zip_path, tmp_path))

    load_row = store_of(persistence).load
    assert (load_row.companies_in_file, load_row.companies_changed) == (1, 1)
    assert load_row.attempt_error is None
    assert load_row.loaded_at == load_row.attempt_started_at == MORNING
    assert load_row.attempt_finished_at is not None


async def test_writes_only_the_companies_whose_entry_changed(
    persistence: Persistence, tmp_path: Path
) -> None:
    zip_path = tmp_path / "companyfacts.zip"
    write_zip(zip_path, (APPLE, NOVEMBER_6), (MICROSOFT, OCTOBER_30))
    await load(persistence, settings_for(zip_path, tmp_path), now=NIGHT)
    microsoft_before = store_of(persistence).entries[789019]
    write_zip(zip_path, (APPLE, (2026, 11, 29, 0, 0, 0)), (MICROSOFT, OCTOBER_30))

    result = await load(persistence, settings_for(zip_path, tmp_path), now=MORNING)

    store = store_of(persistence)
    assert result is not None
    assert (result.companies_in_file, result.companies_changed) == (2, 1)
    assert store.entries[320193].zip_entry_date == datetime(2026, 11, 29)
    assert store.entries[789019] is microsoft_before


async def test_loads_once_after_each_nightly_recompile(
    persistence: Persistence, tmp_path: Path
) -> None:
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, NOVEMBER_6))
    settings = settings_for(zip_path, tmp_path)

    first = await load(persistence, settings, now=MORNING)
    later_that_day = await load(persistence, settings, now=MORNING.replace(hour=22))

    assert first is not None
    assert later_that_day is None


async def test_waits_before_trying_a_failed_load_again(
    persistence: Persistence, tmp_path: Path
) -> None:
    store_of(persistence).load = CompanyFactsLoad(
        attempt_started_at=MORNING.replace(hour=13, minute=30), attempt_error="UpstreamError"
    )
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, NOVEMBER_6))

    assert await load(persistence, settings_for(zip_path, tmp_path)) is None
    assert await load(persistence, settings_for(zip_path, tmp_path), now=MORNING.replace(hour=15))


async def test_leaves_the_load_to_the_process_that_claimed_it(
    persistence: Persistence, tmp_path: Path
) -> None:
    store_of(persistence).claimed_elsewhere = True
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, NOVEMBER_6))

    assert await load(persistence, settings_for(zip_path, tmp_path)) is None
    assert store_of(persistence).entries == {}


async def test_downloads_the_file_and_deletes_it_once_loaded(
    persistence: Persistence, tmp_path: Path
) -> None:
    zipped = write_zip(tmp_path / "source.zip", (APPLE, NOVEMBER_6)).read_bytes()
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    requested: list[str] = []

    def sec(request: httpx2.Request) -> httpx2.Response:
        requested.append(str(request.url))
        return httpx2.Response(
            200, content=zipped, headers={"Last-Modified": "Sun, 29 Nov 2026 06:12:00 GMT"}
        )

    await load(persistence, settings_for(None, downloads), transport=httpx2.MockTransport(sec))

    assert requested == [ZIP_URL]
    assert list(downloads.iterdir()) == []
    load_row = store_of(persistence).load
    assert load_row.loaded_file_modified_at == datetime(2026, 11, 29, 6, 12, tzinfo=UTC)
    assert 320193 in store_of(persistence).entries


async def test_renews_the_download_lease_while_data_arrives(
    persistence: Persistence, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("edgar_mcp.upstream.client._RENEW_DOWNLOAD_LEASE_EVERY_SECONDS", 0)
    zipped = write_zip(tmp_path / "source.zip", (APPLE, NOVEMBER_6)).read_bytes()
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    pacer = FakePacer()

    await load(
        persistence,
        settings_for(None, downloads),
        transport=httpx2.MockTransport(lambda _: httpx2.Response(200, content=zipped)),
        pacer=pacer,
    )

    assert pacer.held == ["bulk_zip"]
    assert pacer.renewals >= 1


async def test_records_a_failed_download_and_keeps_no_partial_file(
    persistence: Persistence, tmp_path: Path
) -> None:
    failing = httpx2.MockTransport(lambda _: httpx2.Response(503))

    with pytest.raises(Exception, match="503"):
        await load(persistence, settings_for(None, tmp_path), transport=failing)

    assert list(tmp_path.iterdir()) == []
    load_row = store_of(persistence).load
    assert (load_row.attempt_error, load_row.loaded_at) == ("UpstreamError", None)
    assert load_row.attempt_finished_at is not None


async def test_fails_the_load_on_an_entry_that_does_not_match_its_crc(
    persistence: Persistence, tmp_path: Path
) -> None:
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, NOVEMBER_6))
    corrupt_first_crc(zip_path)

    with pytest.raises(Exception, match="CIK 320193"):
        await load(persistence, settings_for(zip_path, tmp_path))

    assert store_of(persistence).entries == {}
    assert store_of(persistence).load.attempt_error == "CorruptCompanyFactsError"


async def test_records_nothing_when_cancelled_mid_load(
    persistence: Persistence, tmp_path: Path
) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    requested = asyncio.Event()

    async def never_answers(_: httpx2.Request) -> httpx2.Response:
        requested.set()
        await asyncio.Event().wait()
        raise AssertionError

    loading = asyncio.create_task(
        load(
            persistence,
            settings_for(None, downloads),
            transport=httpx2.MockTransport(never_answers),
        )
    )
    await requested.wait()
    loading.cancel()
    with pytest.raises(asyncio.CancelledError):
        await loading

    load_row = store_of(persistence).load
    assert load_row.attempt_started_at == MORNING
    assert (load_row.attempt_finished_at, load_row.attempt_error) == (None, None)
    assert list(downloads.iterdir()) == []


async def test_does_nothing_while_loading_is_off(persistence: Persistence, tmp_path: Path) -> None:
    zip_path = write_zip(tmp_path / "companyfacts.zip", (APPLE, NOVEMBER_6))
    settings = settings_for(zip_path, tmp_path).model_copy(update={"load_enabled": False})

    assert await load(persistence, settings) is None
