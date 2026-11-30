# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

import httpx2
from pydantic import BaseModel
from pydantic import TypeAdapter
import pytest

from edgar_mcp.upstream import open_upstream
from edgar_mcp.upstream import UpstreamError
from edgar_mcp.upstream import UpstreamSettings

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

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.statuses.pop(0), headers=self.headers, json=self.body)


async def request(settings: UpstreamSettings, answers: Answers, url: str = URL) -> Company:
    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstream:
        return await upstream.request(url, COMPANY)


async def test_parses_the_body_into_the_model(upstream_settings: UpstreamSettings) -> None:
    assert await request(upstream_settings, Answers(200)) == Company(name="Apple Inc.")


async def test_names_the_company_and_its_contact_in_the_user_agent(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(200)

    await request(upstream_settings, answers)

    assert answers.requests[0].headers["User-Agent"] == "Example Inc. admin@example.com"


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

    with pytest.raises(ValueError, match="is not an SEC URL"):
        await request(upstream_settings, answers, url)
    assert answers.requests == []


async def test_retries_a_server_error_until_it_succeeds(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(503, 502, 200)

    assert await request(upstream_settings, answers) == Company(name="Apple Inc.")
    assert len(answers.requests) == 3


async def test_gives_up_after_the_last_attempt(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(503, 503, 503)

    with pytest.raises(UpstreamError, match="503 Service Unavailable for GET"):
        await request(upstream_settings, answers)
    assert len(answers.requests) == 3


@pytest.mark.parametrize("status", [403, 404, 429])
async def test_does_not_retry_a_client_error_or_a_throttle(
    upstream_settings: UpstreamSettings, status: int
) -> None:
    answers = Answers(status)

    with pytest.raises(UpstreamError, match=str(status)):
        await request(upstream_settings, answers)
    assert len(answers.requests) == 1


async def test_keeps_the_error_body_out_of_the_error_and_the_log(
    upstream_settings: UpstreamSettings, caplog: pytest.LogCaptureFixture
) -> None:
    answers = Answers(400, body={"error": "Bad query: Acme Holdings merger"})

    with pytest.raises(UpstreamError) as error:
        await request(upstream_settings, answers)

    assert str(error.value) == f"400 Bad Request for GET {URL}"
    assert [record.getMessage() for record in caplog.records] == [f"400 Bad Request for GET {URL}"]
    assert "Acme" not in caplog.text


@pytest.mark.parametrize("user_agent", ["", "Example Inc.", "admin@example.com"])
def test_refuses_a_user_agent_without_a_company_and_a_contact(user_agent: str) -> None:
    with pytest.raises(ValueError, match="user_agent"):
        UpstreamSettings(user_agent=user_agent, _env_file=None)  # pyright: ignore[reportCallIssue]
