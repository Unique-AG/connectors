# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

import httpx2
from mcp_configs import RetrySettings
from pydantic import AnyHttpUrl
from pydantic import BaseModel
from pydantic import TypeAdapter
from pydantic import ValidationError
import pytest

from tests.offline_server import SIGNED_IN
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
        upstream = upstreams.of(SIGNED_IN)
        return await upstream.request(method, path, THING)


@pytest.fixture
def settings(upstream_settings: UpstreamSettings) -> UpstreamSettings:
    """Three attempts that never sleep, whatever the fake upstream settings say."""
    retry = RetrySettings(max_attempts=3, max_wait_seconds=0, statuses=frozenset({429, 503}))
    return upstream_settings.model_copy(update={"retry": retry})


async def test_parses_the_body_into_the_model(settings: UpstreamSettings) -> None:
    assert await request(settings, Answers(200)) == Thing(name="anvil")


async def test_names_the_user_on_every_request(settings: UpstreamSettings) -> None:
    answers = Answers(200)

    await request(settings, answers)

    headers = answers.requests[0].headers
    assert headers["x-company-id"] == "company-1"
    assert headers["x-user-id"] == "user-1"
    assert "Authorization" not in headers
    assert "x-service-id" not in headers


class TestThroughTheGateway:
    @pytest.fixture
    def settings(self, settings: UpstreamSettings) -> UpstreamSettings:
        return settings.model_copy(update={"send_access_token": True})

    async def test_sends_the_users_own_token_and_no_other_identity(
        self, settings: UpstreamSettings
    ) -> None:
        answers = Answers(200)
        user = SIGNED_IN.model_copy(update={"access_token": "dummy-token"})

        async with open_upstream(settings, httpx2.MockTransport(answers)) as upstreams:
            await upstreams.of(user).request("GET", "/things", THING)

        headers = answers.requests[0].headers
        assert headers["Authorization"] == "Bearer dummy-token"
        assert not {"x-company-id", "x-user-id"} & set(headers)

    async def test_refuses_a_sign_in_without_a_token(self, settings: UpstreamSettings) -> None:
        answers = Answers()

        with pytest.raises(UpstreamError, match="Sign in again"):
            await request(settings, answers)

        assert answers.requests == []

    def test_refuses_to_send_the_token_unencrypted(self) -> None:
        with pytest.raises(ValidationError, match="https://"):
            _ = UpstreamSettings(api_url=AnyHttpUrl("http://gateway"), send_access_token=True)


async def test_keeps_no_token_where_it_is_not_sent(settings: UpstreamSettings) -> None:
    user = SIGNED_IN.model_copy(update={"access_token": "dummy-token"})

    async with open_upstream(settings, httpx2.MockTransport(Answers())) as upstreams:
        assert upstreams.of(user).user == SIGNED_IN


async def test_no_cookie_of_one_user_reaches_another(settings: UpstreamSettings) -> None:
    answers = Answers(200, 200, headers={"Set-Cookie": "session=one"})

    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstreams:
        await upstreams.of(SIGNED_IN).request("GET", "/things", THING)
        other = UniqueUser(company_id="company-2", user_id="user-2")
        await upstreams.of(other).request("GET", "/things", THING)

    assert "Cookie" not in answers.requests[1].headers


async def test_stores_a_file_without_the_user(settings: UpstreamSettings) -> None:
    answers = Answers(201)

    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstreams:
        await upstreams.of(SIGNED_IN).store_file(
            "https://storage.example.com/blob?sig=x",
            in_one_piece(b"abc"),
            mime_type="text/plain",
            byte_size=3,
        )

    sent = answers.requests[0]
    assert sent.headers["Content-Length"] == "3"
    assert not {"x-company-id", "x-user-id"} & set(sent.headers)


async def test_uploads_to_the_configured_host_with_the_key_unique_gave(
    settings: UpstreamSettings,
) -> None:
    inside = settings.model_copy(update={"upload_url": AnyHttpUrl("http://ingestion:8080/upload")})
    answers = Answers(201)

    async with open_upstream(inside, httpx2.MockTransport(answers)) as upstreams:
        await upstreams.of(SIGNED_IN).store_file(
            "https://gateway.example.com/scoped/ingestion/upload?key=k1",
            in_one_piece(b"abc"),
            mime_type="text/plain",
            byte_size=3,
        )

    assert str(answers.requests[0].url) == "http://ingestion:8080/upload?key=k1"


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


async def test_neither_logs_nor_returns_the_error_body(
    settings: UpstreamSettings, caplog: pytest.LogCaptureFixture
) -> None:
    answers = Answers(400, body={"detail": "internal"})

    with pytest.raises(UpstreamError) as error:
        await request(settings, answers)

    assert str(error.value) == "400 Bad Request for GET http://unique-api/things"
    assert [record.getMessage() for record in caplog.records] == [
        "400 Bad Request for GET http://unique-api/things"
    ]


async def test_resends_the_body_of_a_rate_limited_write(settings: UpstreamSettings) -> None:
    answers = Answers(429, 200)

    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstreams:
        upstream = upstreams.of(SIGNED_IN)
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


@pytest.mark.parametrize("retry_after", ["nan", "soon"])
async def test_asks_again_for_a_file_whatever_the_wait_unique_names(
    settings: UpstreamSettings, monkeypatch: pytest.MonkeyPatch, *, retry_after: str
) -> None:
    monkeypatch.setattr("unique_workspace_mcp.upstream.client._PREPARING_WAIT_SECONDS", 0.0)
    answers = Answers(202, 200, headers={"Retry-After": retry_after})

    async with (
        open_upstream(settings, httpx2.MockTransport(answers)) as upstreams,
        upstreams.of(SIGNED_IN).open_file("cont_1") as response,
    ):
        assert response.status_code == 200
