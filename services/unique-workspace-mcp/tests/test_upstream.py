# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

import httpx2
from mcp_configs import RetrySettings
from pydantic import AnyHttpUrl
from pydantic import BaseModel
from pydantic import SecretStr
from pydantic import TypeAdapter
import pytest

from tests.offline_server import LOCAL_USER
from unique_workspace_mcp.contexts import in_one_piece
from unique_workspace_mcp.upstream import open_upstream
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import UpstreamError
from unique_workspace_mcp.upstream import UpstreamSettings


class Thing(BaseModel):
    name: str


THING = TypeAdapter(Thing)


class Answers:
    """Answers each request with the next status, and keeps every request it got."""

    def __init__(
        self, *statuses: int, headers: dict[str, str] | None = None, body: object = None
    ) -> None:
        self.statuses: list[int] = list(statuses)
        self.headers: dict[str, str] = headers or {}
        self.body: object = {"name": "anvil"} if body is None else body
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.statuses.pop(0), headers=self.headers, json=self.body)


async def request(
    settings: UpstreamSettings, answers: Answers, method: str = "GET", *, path: str = "/things"
) -> Thing:
    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstreams:
        upstream = upstreams.of(LOCAL_USER)
        return await upstream.request(method, path, THING)


@pytest.fixture
def settings(upstream_settings: UpstreamSettings) -> UpstreamSettings:
    """Three attempts that never sleep, whatever the fake upstream settings say."""
    retry = RetrySettings(max_attempts=3, max_wait_seconds=0, statuses=frozenset({429, 503}))
    return upstream_settings.model_copy(update={"retry": retry})


async def test_parses_the_body_into_the_model(settings: UpstreamSettings) -> None:
    assert await request(settings, Answers(200)) == Thing(name="anvil")


async def test_names_the_user_and_the_app_on_every_request(settings: UpstreamSettings) -> None:
    answers = Answers(200)

    await request(settings, answers)

    headers = answers.requests[0].headers
    assert headers["x-company-id"] == "company-1"
    assert headers["x-user-id"] == "user-1"
    assert headers["x-app-id"] == "dummy-app"
    assert headers["Authorization"] == "Bearer dummy-api-key"
    assert "x-service-id" not in headers


async def test_no_cookie_of_one_user_reaches_another(settings: UpstreamSettings) -> None:
    answers = Answers(200, 200, headers={"Set-Cookie": "session=one"})

    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstreams:
        await upstreams.of(LOCAL_USER).request("GET", "/things", THING)
        other = UniqueUser(company_id="company-2", user_id="user-2")
        await upstreams.of(other).request("GET", "/things", THING)

    assert "Cookie" not in answers.requests[1].headers


async def test_stores_a_file_without_the_user_or_the_app_key(settings: UpstreamSettings) -> None:
    answers = Answers(201)

    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstreams:
        await upstreams.of(LOCAL_USER).store_file(
            "https://storage.example.com/blob?sig=x",
            in_one_piece(b"abc"),
            mime_type="text/plain",
            byte_size=3,
        )

    sent = answers.requests[0]
    assert sent.headers["Content-Length"] == "3"
    assert not {"Authorization", "x-user-id", "x-app-id"} & set(sent.headers)


async def test_uploads_to_the_configured_host_with_the_key_unique_gave(
    settings: UpstreamSettings,
) -> None:
    inside = settings.model_copy(update={"upload_url": AnyHttpUrl("http://ingestion:8080/upload")})
    answers = Answers(201)

    async with open_upstream(inside, httpx2.MockTransport(answers)) as upstreams:
        await upstreams.of(LOCAL_USER).store_file(
            "https://gateway.example.com/scoped/ingestion/upload?key=k1",
            in_one_piece(b"abc"),
            mime_type="text/plain",
            byte_size=3,
        )

    assert str(answers.requests[0].url) == "http://ingestion:8080/upload?key=k1"


def test_an_app_key_is_only_sent_over_https() -> None:
    with pytest.raises(ValueError, match="only sent over https"):
        UpstreamSettings(
            api_url=AnyHttpUrl("http://unique-api"), app_id="app", api_key=SecretStr("key")
        )


async def test_retries_a_rate_limit_until_it_succeeds(settings: UpstreamSettings) -> None:
    answers = Answers(429, 503, 200)

    assert await request(settings, answers) == Thing(name="anvil")
    assert len(answers.requests) == 3


async def test_gives_up_after_the_last_attempt(settings: UpstreamSettings) -> None:
    answers = Answers(503, 503, 503)

    with pytest.raises(UpstreamError, match="503 Service Unavailable for GET"):
        await request(settings, answers)
    assert len(answers.requests) == 3


async def test_does_not_retry_a_client_error(settings: UpstreamSettings) -> None:
    answers = Answers(404)

    with pytest.raises(UpstreamError, match="404 Not Found"):
        await request(settings, answers)
    assert len(answers.requests) == 1


async def test_does_not_wait_longer_than_the_retry_settings_allow(
    settings: UpstreamSettings,
) -> None:
    answers = Answers(429, headers={"Retry-After": "3600"})

    with pytest.raises(UpstreamError, match="429"):
        await request(settings, answers)
    assert len(answers.requests) == 1


@pytest.mark.parametrize("method", ["POST", "PATCH"])
async def test_does_not_resend_a_write_that_may_have_been_applied(
    settings: UpstreamSettings, method: str
) -> None:
    answers = Answers(503)

    with pytest.raises(UpstreamError, match="503"):
        await request(settings, answers, method)
    assert len(answers.requests) == 1


async def test_logs_the_error_body_but_does_not_return_it(
    settings: UpstreamSettings, caplog: pytest.LogCaptureFixture
) -> None:
    answers = Answers(400, body={"detail": "internal"})

    with pytest.raises(UpstreamError) as error:
        await request(settings, answers)

    assert str(error.value) == "400 Bad Request for GET https://api.example.com/public/chat/things"
    assert [record.getMessage() for record in caplog.records] == [
        '400 Bad Request for GET https://api.example.com/public/chat/things: {"detail":"internal"}'
    ]


async def test_resends_the_body_of_a_rate_limited_write(settings: UpstreamSettings) -> None:
    answers = Answers(429, 200)

    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstreams:
        upstream = upstreams.of(LOCAL_USER)
        await upstream.request("POST", "/things", THING, json={"name": "anvil"})

    assert [sent.read() for sent in answers.requests] == [b'{"name":"anvil"}'] * 2


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
async def test_resends_an_idempotent_write_on_an_unavailable_upstream(
    settings: UpstreamSettings, method: str
) -> None:
    answers = Answers(503, 200)

    assert await request(settings, answers, method) == Thing(name="anvil")
    assert len(answers.requests) == 2


@pytest.mark.parametrize("method", ["POST", "PATCH"])
async def test_resends_any_write_the_upstream_rate_limited(
    settings: UpstreamSettings, method: str
) -> None:
    answers = Answers(429, 200)

    assert await request(settings, answers, method) == Thing(name="anvil")
    assert len(answers.requests) == 2


async def test_a_body_that_does_not_fit_the_model_is_an_upstream_error(
    settings: UpstreamSettings,
) -> None:
    with pytest.raises(UpstreamError, match="Unexpected response: name: Field required"):
        await request(settings, Answers(200, body={"title": "anvil"}))


@pytest.mark.parametrize(
    "path", ["https://elsewhere.example.com/things", "//elsewhere", "/content/../space", "/a?b=c"]
)
async def test_refuses_anything_but_a_plain_path(settings: UpstreamSettings, path: str) -> None:
    with pytest.raises(ValueError, match="is not a path"):
        await request(settings, Answers(200), path=path)
