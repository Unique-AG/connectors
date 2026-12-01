# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from datetime import UTC
from pathlib import Path
from typing import ClassVar, override

import httpx2
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import TypeAdapter
import pytest

from edgar_mcp.shared import CachedResponse
from edgar_mcp.shared import call_deadline
from edgar_mcp.upstream import open_upstream
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError
from edgar_mcp.upstream import UpstreamSettings
from tests.offline_server import FakePacer
from tests.offline_server import FakeResponseCache

URL = "https://data.sec.gov/submissions/CIK0000320193.json"


class Company(BaseModel):
    name: str


COMPANY = TypeAdapter(Company)


class Answers:
    """Answers each request with the next status, and keeps every request it got."""

    def __init__(
        self, *statuses: int, headers: dict[str, str] | None = None, body: object = None
    ) -> None:
        self.statuses: list[int] = list(statuses)
        self.headers: dict[str, str] = headers or {}
        self.body: object = {"name": "Apple Inc."} if body is None else body
        self.requests: list[httpx2.Request] = []

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        await asyncio.sleep(0)
        return httpx2.Response(self.statuses.pop(0), headers=self.headers, json=self.body)


class Sec(BaseModel):
    """The client under test, with the cache and the pacer it was given."""

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True)

    upstream: Upstream
    cache: FakeResponseCache
    pacer: FakePacer

    async def company(self, url: str = URL) -> Company:
        answer = await self.upstream.get_json(url, COMPANY, kind="submissions", ttl_seconds=1800)
        return answer.value


@asynccontextmanager
async def open_sec(settings: UpstreamSettings, answers: Answers) -> AsyncGenerator[Sec]:
    cache, pacer = FakeResponseCache(), FakePacer()
    async with open_upstream(
        settings, httpx2.MockTransport(answers), cache=cache, pacer=pacer
    ) as upstream:
        yield Sec(upstream=upstream, cache=cache, pacer=pacer)


async def test_parses_the_body_into_the_model(upstream_settings: UpstreamSettings) -> None:
    async with open_sec(upstream_settings, Answers(200)) as sec:
        assert await sec.company() == Company(name="Apple Inc.")


async def test_names_the_company_and_its_contact_in_the_user_agent(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(200)

    async with open_sec(upstream_settings, answers) as sec:
        await sec.company()

    assert answers.requests[0].headers["User-Agent"] == "Example Inc. admin@example.com"


async def test_sends_each_request_inside_the_pacer(upstream_settings: UpstreamSettings) -> None:
    async with open_sec(upstream_settings, Answers(503, 200)) as sec:
        await sec.company()

        assert sec.pacer.held == ["submissions", "submissions"]


async def test_caches_the_answer_for_its_ttl(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(200)

    async with open_sec(upstream_settings, answers) as sec:
        first = await sec.company()
        second = await sec.company()

        assert first == second == Company(name="Apple Inc.")
        assert len(answers.requests) == 1
        assert sec.cache.ttls[URL] == ("submissions", 1800)


async def test_fetches_a_url_once_for_concurrent_callers(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(200, 200)

    async with open_sec(upstream_settings, answers) as sec:
        results = await asyncio.gather(sec.company(), sec.company())

    assert results == [Company(name="Apple Inc.")] * 2
    assert len(answers.requests) == 1


@pytest.mark.parametrize("status", [403, 429])
async def test_pauses_every_request_when_the_sec_throttles(
    upstream_settings: UpstreamSettings, status: int
) -> None:
    answers = Answers(status)

    async with open_sec(upstream_settings, answers) as sec:
        with pytest.raises(UpstreamError, match="The SEC is busy.*about 600 seconds"):
            await sec.company()

        assert sec.pacer.pauses == [600]
    assert len(answers.requests) == 1


async def test_answers_busy_without_a_request_when_the_budget_is_spent(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(200)

    async with open_sec(upstream_settings, answers) as sec:
        sec.pacer.busy_for = 12.4
        with pytest.raises(UpstreamError, match="Try again in about 13 seconds"):
            await sec.company()

    assert answers.requests == []


async def test_does_not_cache_a_failure(upstream_settings: UpstreamSettings) -> None:
    async with open_sec(upstream_settings, Answers(404)) as sec:
        with pytest.raises(UpstreamError, match="404"):
            await sec.company()

        assert sec.cache.responses == {}


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/submissions/CIK0000320193.json",
        "http://data.sec.gov/submissions/CIK0000320193.json",
        "/submissions/CIK0000320193.json",
    ],
)
async def test_refuses_a_url_off_the_sec(upstream_settings: UpstreamSettings, url: str) -> None:
    answers = Answers(200)

    async with open_sec(upstream_settings, answers) as sec:
        with pytest.raises(ValueError, match="is not an SEC URL"):
            await sec.company(url)
    assert answers.requests == []


async def test_retries_a_server_error_until_it_succeeds(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(503, 502, 200)

    async with open_sec(upstream_settings, answers) as sec:
        assert await sec.company() == Company(name="Apple Inc.")
    assert len(answers.requests) == 3


async def test_gives_up_after_the_last_attempt(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(503, 503, 503)

    async with open_sec(upstream_settings, answers) as sec:
        with pytest.raises(UpstreamError, match="503 Service Unavailable for GET"):
            await sec.company()
    assert len(answers.requests) == 3


async def test_does_not_retry_a_client_error(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(404)

    async with open_sec(upstream_settings, answers) as sec:
        with pytest.raises(UpstreamError, match="404"):
            await sec.company()
    assert len(answers.requests) == 1


async def test_keeps_the_error_body_out_of_the_error_and_the_log(
    upstream_settings: UpstreamSettings, caplog: pytest.LogCaptureFixture
) -> None:
    answers = Answers(400, body={"error": "Bad query: Acme Holdings merger"})

    async with open_sec(upstream_settings, answers) as sec:
        with pytest.raises(UpstreamError) as error:
            await sec.company()

    assert str(error.value) == f"The SEC answered 400 Bad Request for GET {URL}"
    assert "Acme" not in caplog.text


async def test_logs_an_error_status_without_the_company_in_the_url(
    upstream_settings: UpstreamSettings, caplog: pytest.LogCaptureFixture
) -> None:
    async with open_sec(upstream_settings, Answers(404)) as sec:
        with pytest.raises(UpstreamError):
            await sec.company()

    [record] = caplog.records
    assert record.getMessage() == "The SEC answered with an error status"
    fields = vars(record)
    assert (fields["kind"], fields["status"], fields["host"]) == (
        "submissions",
        404,
        "data.sec.gov",
    )
    assert "320193" not in str(fields)


class _SlowAnswers(Answers):
    @override
    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(1)
        return await super().__call__(request)


async def test_gives_a_request_only_the_time_its_call_has_left(
    upstream_settings: UpstreamSettings,
) -> None:
    async with open_sec(upstream_settings, _SlowAnswers(200)) as sec:
        with (
            call_deadline(0.1),
            pytest.raises(UpstreamError, match="did not answer in the time this call has"),
        ):
            await sec.company()

        assert sec.cache.responses == {}


async def test_does_not_retry_when_the_wait_would_outlast_the_call(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(503, 200, headers={"Retry-After": "5"})

    async with open_sec(upstream_settings, answers) as sec:
        with call_deadline(2), pytest.raises(UpstreamError, match="503 Service Unavailable"):
            await sec.company()

    assert len(answers.requests) == 1


async def test_reports_a_body_that_does_not_fit_the_model(
    upstream_settings: UpstreamSettings,
) -> None:
    async with open_sec(upstream_settings, Answers(200, body={"title": "Apple"})) as sec:
        with pytest.raises(UpstreamError, match="Unexpected answer from the SEC: name: Field"):
            await sec.company()

        assert sec.cache.responses == {}


async def test_does_not_cache_a_page_that_is_not_a_filing_index(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(200, 200, body={"message": "Request rate threshold exceeded"})

    async with open_sec(upstream_settings, answers) as sec:
        for _ in range(2):
            with pytest.raises(UpstreamError, match="not a filing index"):
                await sec.upstream.filing_index(320193, "0000320193-26-000026")

        assert sec.cache.responses == {}
        assert len(answers.requests) == 2


async def test_does_not_cache_an_sec_error_sent_as_a_document(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(200, 200, body={"message": "Request rate threshold exceeded"})

    async with open_sec(upstream_settings, answers) as sec:
        for _ in range(2):
            with pytest.raises(UpstreamError, match="an error, not the document"):
                await sec.upstream.document(320193, "0000320193-26-000026", "aapl-20260926.htm")

        assert sec.cache.responses == {}
        assert len(answers.requests) == 2


async def test_keeps_a_frame_fetched_while_a_late_not_found_was_on_its_way(
    upstream_settings: UpstreamSettings,
) -> None:
    url = "https://data.sec.gov/api/xbrl/frames/us-gaap/Revenues/USD/CY2025.json"
    fetched = CachedResponse(
        body=b'{"taxonomy": "us-gaap", "label": "Revenues", "data": []}',
        content_type="application/json",
        fetched_at=datetime.now(UTC),
    )

    class _FetchedMeanwhile(Answers):
        cache: FakeResponseCache | None = None

        @override
        async def __call__(self, request: httpx2.Request) -> httpx2.Response:
            assert self.cache is not None
            # Another call fetched the frame and cached it while this one's 404 came back.
            self.cache.responses[url] = fetched
            return await super().__call__(request)

    answers = _FetchedMeanwhile(404)
    async with open_sec(upstream_settings, answers) as sec:
        answers.cache = sec.cache
        assert await sec.upstream.frame("us-gaap:Revenues", unit="USD", period="CY2025") is None

        assert sec.cache.responses[url] == fetched


@pytest.mark.parametrize("user_agent", ["", "Example Inc.", "admin@example.com"])
def test_refuses_a_user_agent_without_a_company_and_a_contact(user_agent: str) -> None:
    with pytest.raises(ValueError, match="user_agent"):
        UpstreamSettings(user_agent=user_agent, _env_file=None)  # pyright: ignore[reportCallIssue]


class _PacerFailingToGiveBack(FakePacer):
    """Gives a turn, then fails to give it back, as a lost database connection would."""

    @asynccontextmanager
    @override
    async def hold(self, kind: str, /) -> AsyncGenerator[None]:
        async with super().hold(kind):
            yield
        raise ConnectionError


class _TrackedBody(httpx2.AsyncByteStream):
    def __init__(self) -> None:
        self.closed: bool = False

    @override
    async def __aiter__(self) -> AsyncGenerator[bytes]:
        yield b"zip"

    @override
    async def aclose(self) -> None:
        self.closed = True


async def test_closes_the_download_when_its_turn_fails_to_end(
    upstream_settings: UpstreamSettings, tmp_path: Path
) -> None:
    body = _TrackedBody()
    sec = httpx2.MockTransport(lambda _: httpx2.Response(200, stream=body))

    async with open_upstream(
        upstream_settings, sec, cache=FakeResponseCache(), pacer=_PacerFailingToGiveBack()
    ) as upstream:
        with pytest.raises(ConnectionError):
            await upstream.download_companyfacts(tmp_path / "companyfacts.zip")

    assert body.closed
