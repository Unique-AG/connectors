# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

import httpx2
from mcp_configs import PostgresSettings
from mcp_configs import RetrySettings
from pydantic import AnyHttpUrl
from pydantic import SecretStr
from pydantic import ValidationError
import pytest

from referrals_mcp.main import _secrets
from referrals_mcp.persistence import PersistenceSettings
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import SPACE_CONTROLLER_DELETE_CHAT
from referrals_mcp.upstream import SpaceControllerDeleteChatPath
from referrals_mcp.upstream import SpaceControllerDeleteChatRequest
from referrals_mcp.upstream import UpstreamError
from referrals_mcp.upstream import UpstreamSettings
from tests.offline_server import without_env_file

DELETE = SpaceControllerDeleteChatRequest(path=SpaceControllerDeleteChatPath(chat_id="chat_1"))


class Answers:
    """Answers each request with the next status, and keeps every request it got."""

    def __init__(self, *statuses: int) -> None:
        self.statuses: list[int] = list(statuses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.statuses.pop(0), json={"id": "chat_1", "object": "chat"})


async def delete_chat(settings: UpstreamSettings, answers: Answers, user: str = "user_fake") -> str:
    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstreams:
        return (await upstreams.of(user).call(SPACE_CONTROLLER_DELETE_CHAT, DELETE)).id


@pytest.fixture
def settings(upstream_settings: UpstreamSettings) -> UpstreamSettings:
    """Three attempts that never sleep, whatever the fake upstream settings say."""
    retry = RetrySettings(max_attempts=3, max_wait_seconds=0, statuses=frozenset({429, 503}))
    return upstream_settings.model_copy(update={"retry": retry})


async def test_calls_the_spec_path_at_the_configured_url(settings: UpstreamSettings) -> None:
    answers = Answers(200)

    assert await delete_chat(settings, answers) == "chat_1"
    assert str(answers.requests[0].url) == "http://unique-api.test/space/chat/chat_1"
    assert answers.requests[0].method == "DELETE"


async def test_sends_the_trusted_identity_at_the_spec_version_and_no_service_id(
    settings: UpstreamSettings,
) -> None:
    answers = Answers(200)

    await delete_chat(settings, answers)

    headers = answers.requests[0].headers
    assert headers["x-company-id"] == "company_fake"
    assert headers["x-user-id"] == "user_fake"
    assert headers["x-api-version"] == "2026-03-01"
    assert "x-service-id" not in headers
    assert "authorization" not in headers


async def test_calls_as_each_pool_user_through_that_user_s_client(
    settings: UpstreamSettings,
) -> None:
    answers = Answers(200, 200)

    _ = await delete_chat(settings, answers, "user_fake_3")
    _ = await delete_chat(settings, answers, "user_fake")

    assert [request.headers["x-user-id"] for request in answers.requests] == [
        "user_fake_3",
        "user_fake",
    ]


async def test_retries_as_the_settings_say(settings: UpstreamSettings) -> None:
    answers = Answers(503, 503, 503)

    with pytest.raises(UpstreamError, match="503 Service Unavailable for DELETE"):
        await delete_chat(settings, answers)
    assert len(answers.requests) == 3


async def test_sends_the_app_key_through_the_gateway(settings: UpstreamSettings) -> None:
    gateway = settings.model_copy(
        update={
            "api_url": AnyHttpUrl("https://api.example.com/public/chat"),
            "app_id": "app_fake",
            "api_key": SecretStr("ukey_fake"),
        }
    )
    answers = Answers(200)

    await delete_chat(gateway, answers)

    request = answers.requests[0]
    assert str(request.url) == "https://api.example.com/public/chat/space/chat/chat_1"
    assert request.headers["authorization"] == "Bearer ukey_fake"
    assert request.headers["x-app-id"] == "app_fake"
    assert request.headers["x-user-id"] == "user_fake"
    assert "x-service-id" not in request.headers


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"UPSTREAM_APP_ID": "app_fake"}, "together, or neither"),
        ({"UPSTREAM_API_KEY": "ukey_fake"}, "together, or neither"),
        (
            {"UPSTREAM_APP_ID": "app_fake", "UPSTREAM_API_KEY": "ukey_fake"},
            "only sent over https",
        ),
    ],
)
def test_refuses_half_a_gateway_key_or_one_sent_without_tls(
    monkeypatch: pytest.MonkeyPatch, fields: dict[str, str], problem: str
) -> None:
    monkeypatch.setenv("UPSTREAM_API_URL", "http://unique-api.test")
    monkeypatch.setenv("UPSTREAM_COMPANY_ID", "company_fake")
    monkeypatch.setenv("UPSTREAM_USER_IDS", '["user_fake"]')
    for name, value in fields.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=problem):
        _ = without_env_file(UpstreamSettings)


def test_refuses_a_pool_that_names_a_user_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UPSTREAM_API_URL", "http://unique-api.test")
    monkeypatch.setenv("UPSTREAM_COMPANY_ID", "company_fake")
    monkeypatch.setenv("UPSTREAM_USER_IDS", '["user_fake", "user_fake"]')

    with pytest.raises(ValidationError, match="more than once"):
        _ = without_env_file(UpstreamSettings)


def test_redacts_the_gateway_key_from_every_log_line(settings: UpstreamSettings) -> None:
    gateway = settings.model_copy(
        update={
            "api_url": AnyHttpUrl("https://api.example.com/public/chat"),
            "app_id": "app_fake",
            "api_key": SecretStr("ukey_fake"),
        }
    )

    database = PersistenceSettings(
        database=without_env_file(
            PostgresSettings, url=SecretStr("postgresql://app:db-password@db.test/app")
        )
    )

    assert _secrets(None, gateway, database, charging=None) == ("ukey_fake", "db-password")
    assert _secrets(None, settings, database, charging=None) == ("db-password",)
