import asyncio
import base64
from collections.abc import Iterator
import hashlib
import secrets
import time

from cryptography.fernet import Fernet
from fastmcp import FastMCP
import httpx2
from mcp_configs import ServerSettings
from pydantic import AnyUrl
from pydantic import Secret
from pydantic import SecretStr
from pydantic import TypeAdapter
from pydantic import ValidationError
import pytest
from starlette.testclient import TestClient

from referrals_mcp.mcp import ClientAuthSettings
from referrals_mcp.mcp import http_app
from referrals_mcp.mcp import RegisteredClient
from referrals_mcp.mcp import StaticClientAuthProvider
from referrals_mcp.upstream import UpstreamSettings
from tests.offline_server import BASE_URL
from tests.offline_server import build_server
from tests.offline_server import FakeSpace
from tests.offline_server import without_env_file

CLIENT_ID = "bank-client"
CLIENT_SECRET = "s" * 40
OTHER_ID = "other-client"
OTHER_SECRET = "o" * 40
CALLBACK = "https://hub.example/oauth/callback"
VERIFIER = secrets.token_urlsafe(48)
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
)
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
JSON = TypeAdapter(dict[str, object])


@pytest.fixture
def auth_settings() -> ClientAuthSettings:
    return client_auth_settings()


def client_auth_settings(secret: str = CLIENT_SECRET) -> ClientAuthSettings:
    """Two clients, as two companies have: the tests sign in as the first unless they say."""
    return without_env_file(
        ClientAuthSettings,
        clients=[
            RegisteredClient(id=CLIENT_ID, alias="client-01"),
            RegisteredClient(id=OTHER_ID, alias="client-02", max_running_jobs=3),
        ],
        client_secret={"client_01": Secret(secret), "client_02": Secret(OTHER_SECRET)},
        redirect_uris=[AnyUrl(CALLBACK)],
        token_signing_key=SecretStr("k" * 40),
        access_token_minutes=60,
        refresh_token_days=30,
    )


@pytest.fixture
def server(
    upstream_settings: UpstreamSettings, *, space: FakeSpace, auth_settings: ClientAuthSettings
) -> FastMCP:
    return build_server(upstream_settings, space.transport(), auth=auth_settings)


@pytest.fixture
def provider(server: FastMCP) -> StaticClientAuthProvider:
    assert isinstance(server.auth, StaticClientAuthProvider)
    return server.auth


@pytest.fixture
def http(server: FastMCP, server_settings: ServerSettings) -> Iterator[TestClient]:
    with TestClient(
        http_app(server, server_settings), base_url=BASE_URL, follow_redirects=False
    ) as client:
        yield client


def authorize(http: TestClient, **overrides: str) -> str:
    """Asks for a code and returns where the server sent the browser."""
    return request_code(http, **overrides).headers.get("location", "")


def request_code(http: TestClient, **overrides: str) -> httpx2.Response:
    params = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": CALLBACK,
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": "state-1",
        **overrides,
    }
    return http.get("/authorize", params=params)


def code_from(location: str) -> str:
    return httpx2.URL(location).params["code"]


def token(
    http: TestClient,
    data: dict[str, str],
    *,
    secret: str = CLIENT_SECRET,
    client_id: str = CLIENT_ID,
) -> dict[str, object]:
    """Posts to `/token` as the Unique MCP Hub does: the id and secret in Basic auth only."""
    response = http.post("/token", data=data, auth=(client_id, secret))
    return {"status": response.status_code, **JSON.validate_json(response.content)}


def code_grant(http: TestClient) -> dict[str, str]:
    """A fresh code, with what `/token` needs to exchange it."""
    return {
        "grant_type": "authorization_code",
        "code": code_from(authorize(http)),
        "redirect_uri": CALLBACK,
        "code_verifier": VERIFIER,
    }


def sign_in(http: TestClient) -> dict[str, object]:
    return token(http, code_grant(http))


def other_code_grant(http: TestClient) -> dict[str, str]:
    """A fresh code for the second client."""
    return {**code_grant(http), "code": code_from(authorize(http, client_id=OTHER_ID))}


def sign_in_other(http: TestClient) -> dict[str, object]:
    """Signs in as the second client, as another company's MCP client does."""
    return token(http, other_code_grant(http), client_id=OTHER_ID, secret=OTHER_SECRET)


def ping(http: TestClient, access_token: str | None) -> int:
    headers = dict(MCP_HEADERS)
    if access_token is not None:
        headers["Authorization"] = f"Bearer {access_token}"
    return http.post("/mcp", json=PING, headers=headers).status_code


def test_offers_no_client_registration(http: TestClient) -> None:
    metadata = JSON.validate_json(http.get("/.well-known/oauth-authorization-server").content)

    assert "registration_endpoint" not in metadata
    assert http.post("/register", json={"redirect_uris": [CALLBACK]}).status_code == 404


def test_sends_a_code_to_the_registered_callback_without_a_sign_in_page(
    http: TestClient,
) -> None:
    location = authorize(http)

    assert location.startswith(f"{CALLBACK}?")
    assert httpx2.URL(location).params["state"] == "state-1"


@pytest.mark.parametrize(
    "overrides",
    [{"redirect_uri": "https://attacker.example/callback"}, {"client_id": "someone-else"}],
)
def test_sends_no_code_to_an_unknown_client_or_callback(
    http: TestClient, overrides: dict[str, str]
) -> None:
    response = request_code(http, **overrides)

    assert response.status_code == 400
    assert "location" not in response.headers


def test_accepts_the_client_id_in_the_form_as_well(http: TestClient) -> None:
    tokens = token(http, {**code_grant(http), "client_id": CLIENT_ID})

    assert tokens["status"] == 200


@pytest.mark.parametrize(
    ("basic_id", "form"),
    [("someone-else", {}), (CLIENT_ID, {"client_id": "someone-else"})],
)
def test_refuses_another_client_id(
    http: TestClient, *, basic_id: str, form: dict[str, str]
) -> None:
    tokens = token(http, {**code_grant(http), **form}, client_id=basic_id)

    assert tokens["status"] == 401
    assert tokens["error"] == "invalid_client"


def test_stores_nothing_for_a_code_so_a_flood_of_sign_ins_breaks_none(
    http: TestClient,
) -> None:
    oldest = code_grant(http)
    for _ in range(1100):
        _ = authorize(http)

    assert token(http, oldest)["status"] == 200


def test_exchanges_a_code_the_server_gave_before_a_restart(
    http: TestClient,
    server_settings: ServerSettings,
    *,
    auth_settings: ClientAuthSettings,
    upstream_settings: UpstreamSettings,
    space: FakeSpace,
) -> None:
    exchange = code_grant(http)
    restarted = build_server(
        upstream_settings,
        space.transport(),
        auth=auth_settings,
    )

    with TestClient(http_app(restarted, server_settings), base_url=BASE_URL) as other:
        assert token(other, exchange)["status"] == 200


def test_refuses_a_code_more_than_a_minute_old(
    http: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    exchange = code_grant(http)
    later = time.time() + 61
    monkeypatch.setattr(time, "time", lambda: later)

    tokens = token(http, exchange)

    assert tokens["error"] == "invalid_grant"
    assert "access_token" not in tokens


@pytest.mark.parametrize(
    "code",
    [
        pytest.param("made-up", id="made up"),
        pytest.param(
            Fernet(Fernet.generate_key()).encrypt(b'{"client_id": "bank-client"}').decode(),
            id="sealed with another key",
        ),
    ],
)
def test_refuses_a_code_the_server_did_not_give(http: TestClient, code: str) -> None:
    tokens = token(http, {**code_grant(http), "code": code})

    assert tokens["error"] == "invalid_grant"
    assert "access_token" not in tokens


def test_gives_each_sign_in_a_grant_of_its_own_which_a_refresh_keeps(
    http: TestClient, provider: StaticClientAuthProvider
) -> None:
    first, second = sign_in(http), sign_in(http)
    refreshed = token(
        http, {"grant_type": "refresh_token", "refresh_token": str(first["refresh_token"])}
    )

    grants = [
        asyncio.run(provider.load_access_token(str(tokens["access_token"])))
        for tokens in (first, second, refreshed)
    ]

    subjects = [grant.subject if grant is not None else None for grant in grants]
    assert subjects[0] is not None
    assert subjects[0].startswith("g-")
    assert subjects[0] != subjects[1]
    assert subjects[2] == subjects[0]


def test_refuses_a_refresh_token_of_no_sign_in(
    http: TestClient, provider: StaticClientAuthProvider
) -> None:
    """As every refresh token signed before sign-ins had grants."""
    graceless = provider._require_issuer().issue_refresh_token(
        client_id=CLIENT_ID, scopes=[], jti="old", expires_in=60
    )

    refreshed = token(http, {"grant_type": "refresh_token", "refresh_token": graceless})

    assert refreshed["error"] == "invalid_grant"


def test_exchanges_the_code_for_tokens_that_open_the_mcp_endpoint(http: TestClient) -> None:
    tokens = sign_in(http)

    assert tokens["status"] == 200
    assert ping(http, str(tokens["access_token"])) == 200


def test_refuses_the_mcp_endpoint_without_a_valid_token(http: TestClient) -> None:
    assert ping(http, None) == 401
    assert ping(http, "not-a-token") == 401


def test_refuses_a_refresh_token_as_an_access_token(http: TestClient) -> None:
    tokens = sign_in(http)

    assert ping(http, str(tokens["refresh_token"])) == 401


def test_refuses_an_expired_access_token(
    http: TestClient, provider: StaticClientAuthProvider
) -> None:
    expired = provider._require_issuer().issue_access_token(
        client_id=CLIENT_ID, scopes=[], jti="expired", expires_in=-1, subject="g-test"
    )

    assert ping(http, expired) == 401


def test_refuses_a_wrong_client_secret(http: TestClient) -> None:
    tokens = token(http, code_grant(http), secret="wrong" * 8)

    assert tokens["status"] == 401
    assert tokens["error"] == "invalid_client"


def test_signs_each_client_in_with_its_own_secret(http: TestClient) -> None:
    own, other = sign_in(http), sign_in_other(http)

    assert ping(http, str(own["access_token"])) == 200
    assert ping(http, str(other["access_token"])) == 200


def test_refuses_one_client_s_secret_for_the_other(http: TestClient) -> None:
    tokens = token(http, other_code_grant(http), client_id=OTHER_ID, secret=CLIENT_SECRET)

    assert tokens["status"] == 401
    assert tokens["error"] == "invalid_client"


def test_refuses_one_client_s_code_to_the_other(http: TestClient) -> None:
    tokens = token(http, code_grant(http), client_id=OTHER_ID, secret=OTHER_SECRET)

    assert tokens["status"] == 401
    assert tokens["error"] == "invalid_grant"


def test_refuses_one_client_s_refresh_token_to_the_other(http: TestClient) -> None:
    tokens = sign_in(http)

    refreshed = token(
        http,
        {"grant_type": "refresh_token", "refresh_token": str(tokens["refresh_token"])},
        client_id=OTHER_ID,
        secret=OTHER_SECRET,
    )

    assert refreshed["status"] == 401
    assert refreshed["error"] == "invalid_grant"


def test_reads_each_client_s_secret_from_the_variable_named_for_its_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_AUTH_CLIENT_SECRET__CLIENT_01", CLIENT_SECRET)
    monkeypatch.setenv(
        "MCP_AUTH_CLIENTS", '[{"id": "bank-client", "alias": "client-01", "max_running_jobs": 4}]'
    )
    monkeypatch.setenv("MCP_AUTH_REDIRECT_URIS", f'["{CALLBACK}"]')
    monkeypatch.setenv("MCP_AUTH_TOKEN_SIGNING_KEY", "k" * 40)

    settings = without_env_file(ClientAuthSettings)

    (client,) = settings.clients
    assert settings.secret(client) == CLIENT_SECRET
    assert settings.max_running_jobs() == {CLIENT_ID: 4}


def test_reads_the_secret_of_an_alias_with_two_dashes_in_a_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its variable holds `__`, the delimiter the secrets are read by, past the first one."""
    monkeypatch.setenv("MCP_AUTH_CLIENT_SECRET__CLIENT__01", CLIENT_SECRET)
    monkeypatch.setenv("MCP_AUTH_CLIENTS", '[{"id": "bank-client", "alias": "client--01"}]')
    monkeypatch.setenv("MCP_AUTH_REDIRECT_URIS", f'["{CALLBACK}"]')
    monkeypatch.setenv("MCP_AUTH_TOKEN_SIGNING_KEY", "k" * 40)

    settings = without_env_file(ClientAuthSettings)

    (client,) = settings.clients
    assert settings.secret(client) == CLIENT_SECRET


@pytest.mark.parametrize(
    ("clients", "secret", "problem"),
    [
        ('[{"id": "a", "alias": "client-01"}]', None, "CLIENT_SECRET__CLIENT_01 is not set"),
        ('[{"id": "a", "alias": "client-01"}]', "short", "at least 32"),
        (
            '[{"id": "a", "alias": "client-01"}, {"id": "a", "alias": "client-02"}]',
            CLIENT_SECRET,
            "client id more than once",
        ),
    ],
)
def test_refuses_a_client_list_it_cannot_sign_in_with(
    monkeypatch: pytest.MonkeyPatch, *, clients: str, secret: str | None, problem: str
) -> None:
    for alias in ("CLIENT_01", "CLIENT_02"):
        if secret is None:
            monkeypatch.delenv(f"MCP_AUTH_CLIENT_SECRET__{alias}", raising=False)
        else:
            monkeypatch.setenv(f"MCP_AUTH_CLIENT_SECRET__{alias}", secret)
    monkeypatch.setenv("MCP_AUTH_CLIENTS", clients)
    monkeypatch.setenv("MCP_AUTH_REDIRECT_URIS", f'["{CALLBACK}"]')
    monkeypatch.setenv("MCP_AUTH_TOKEN_SIGNING_KEY", "k" * 40)

    with pytest.raises(ValidationError, match=problem):
        _ = without_env_file(ClientAuthSettings)


def test_refuses_a_wrong_pkce_verifier(http: TestClient) -> None:
    tokens = token(http, {**code_grant(http), "code_verifier": secrets.token_urlsafe(48)})

    assert tokens["error"] == "invalid_grant"
    assert "access_token" not in tokens


def test_refuses_a_code_used_twice(http: TestClient) -> None:
    exchange = code_grant(http)

    first = token(http, exchange)
    second = token(http, exchange)

    assert first["status"] == 200
    assert second["error"] == "invalid_grant"
    assert "access_token" not in second


@pytest.mark.parametrize(
    ("at", "extra"), [(10_000, "="), (5, ".")], ids=["padded", "with a stray character"]
)
def test_refuses_a_used_code_written_another_way(http: TestClient, *, at: int, extra: str) -> None:
    """Fernet's base64 skips characters outside its alphabet and padding past the end."""
    exchange = code_grant(http)
    first = token(http, exchange)
    code = exchange["code"]

    again = token(http, {**exchange, "code": code[:at] + extra + code[at:]})

    assert first["status"] == 200
    assert again["error"] == "invalid_grant"


def test_refuses_an_access_token_of_no_sign_in(
    http: TestClient, provider: StaticClientAuthProvider
) -> None:
    """As every token before sign-ins had grants was: its subject is the client id."""
    shared = provider._require_issuer().issue_access_token(
        client_id=CLIENT_ID, scopes=[], jti="shared", expires_in=60, subject=CLIENT_ID
    )

    assert ping(http, shared) == 401


def test_refreshes_the_tokens(http: TestClient) -> None:
    tokens = sign_in(http)

    refreshed = token(
        http, {"grant_type": "refresh_token", "refresh_token": str(tokens["refresh_token"])}
    )

    assert refreshed["status"] == 200
    assert ping(http, str(refreshed["access_token"])) == 200


def test_refuses_an_access_token_as_a_refresh_token(http: TestClient) -> None:
    tokens = sign_in(http)

    refreshed = token(
        http, {"grant_type": "refresh_token", "refresh_token": str(tokens["access_token"])}
    )

    assert refreshed["error"] == "invalid_grant"
    assert "access_token" not in refreshed


@pytest.mark.parametrize(
    ("signing_key", "mcp_path"),
    [
        pytest.param("o" * 40, "/mcp", id="another key"),
        pytest.param("k" * 40, "/other", id="another audience"),
    ],
)
def test_refuses_a_token_another_server_signed(
    http: TestClient, auth_settings: ClientAuthSettings, *, signing_key: str, mcp_path: str
) -> None:
    other = StaticClientAuthProvider(
        base_url=BASE_URL,
        settings=auth_settings.model_copy(update={"token_signing_key": SecretStr(signing_key)}),
    )
    other.set_mcp_path(mcp_path)
    foreign = other._require_issuer().issue_access_token(
        client_id=CLIENT_ID, scopes=[], jti="foreign", expires_in=60, subject="g-test"
    )

    assert ping(http, foreign) == 401


def form_token(http: TestClient, data: dict[str, str]) -> dict[str, object]:
    """Posts to `/token` with the id and secret in the form, no Basic auth."""
    response = http.post("/token", data=data)
    return {"status": response.status_code, **JSON.validate_json(response.content)}


def basic(credentials: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(credentials.encode()).decode()}


def test_takes_the_id_and_secret_from_the_form_as_well(http: TestClient) -> None:
    tokens = form_token(
        http, {**code_grant(http), "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    )

    assert tokens["status"] == 200


def test_refreshes_with_the_id_and_secret_in_the_form(http: TestClient) -> None:
    refresh = str(sign_in(http)["refresh_token"])

    tokens = form_token(
        http,
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
    )

    assert tokens["status"] == 200


@pytest.mark.parametrize(
    "credentials",
    [
        pytest.param({"client_id": CLIENT_ID}, id="no secret"),
        pytest.param({"client_id": CLIENT_ID, "client_secret": ""}, id="an empty secret"),
        pytest.param({"client_id": CLIENT_ID, "client_secret": "wrong" * 8}, id="a wrong secret"),
    ],
)
def test_refuses_a_form_without_the_right_secret(
    http: TestClient, credentials: dict[str, str]
) -> None:
    tokens = form_token(http, {**code_grant(http), **credentials})

    assert tokens["status"] == 401
    assert tokens["error"] == "invalid_client"


def test_takes_a_lowercase_basic_scheme(http: TestClient) -> None:
    encoded = basic(f"{CLIENT_ID}:{CLIENT_SECRET}")["Authorization"].partition(" ")[2]

    response = http.post(
        "/token", data=code_grant(http), headers={"Authorization": f"basic {encoded}"}
    )

    assert response.status_code == 200


def test_challenges_a_wrong_secret_sent_by_basic_auth(http: TestClient) -> None:
    response = http.post("/token", data=code_grant(http), headers=basic(f"{CLIENT_ID}:{'w' * 40}"))

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == 'Basic realm="token"'


@pytest.mark.parametrize(
    ("form", "description"),
    [
        pytest.param(
            {"client_secret": CLIENT_SECRET}, "Send the client secret one way only.", id="secret"
        ),
        pytest.param({"client_secret": ""}, "Send the client secret one way only.", id="empty"),
    ],
)
def test_refuses_a_secret_sent_both_ways(
    http: TestClient, *, form: dict[str, str], description: str
) -> None:
    tokens = token(http, {**code_grant(http), **form})

    assert tokens["status"] == 400
    assert tokens["error"] == "invalid_request"
    assert tokens["error_description"] == description


def test_refuses_a_repeated_parameter(http: TestClient) -> None:
    body = str(
        httpx2.QueryParams(code_grant(http))
        .add("client_id", CLIENT_ID)
        .add("client_id", "someone-else")
    )

    response = http.post(
        "/token",
        content=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            **basic(f"{CLIENT_ID}:{CLIENT_SECRET}"),
        },
    )

    assert response.status_code == 400
    assert JSON.validate_json(response.content)["error_description"] == "A parameter is repeated."


@pytest.mark.parametrize(
    "authorization",
    [
        pytest.param("Basic not-base64!", id="not base64"),
        pytest.param(basic(CLIENT_ID)["Authorization"], id="no secret"),
        pytest.param(basic(f":{CLIENT_SECRET}")["Authorization"], id="no id"),
    ],
)
def test_refuses_a_malformed_basic_header(http: TestClient, authorization: str) -> None:
    response = http.post("/token", data=code_grant(http), headers={"Authorization": authorization})

    assert response.status_code == 401
    assert JSON.validate_json(response.content)["error"] == "invalid_client"
    assert response.headers["www-authenticate"] == 'Basic realm="token"'


def test_takes_a_form_content_type_in_any_case(http: TestClient) -> None:
    response = http.post(
        "/token",
        content=str(httpx2.QueryParams(code_grant(http))),
        headers={
            "Content-Type": "Application/X-WWW-Form-Urlencoded",
            **basic(f"{CLIENT_ID}:{CLIENT_SECRET}"),
        },
    )

    assert response.status_code == 200


def test_takes_percent_encoded_basic_credentials(
    server_settings: ServerSettings,
    *,
    upstream_settings: UpstreamSettings,
    space: FakeSpace,
) -> None:
    """A form encoder such as the browser's turns `~` into `%7E`."""
    secret = "s~" * 20
    server = build_server(upstream_settings, space.transport(), auth=client_auth_settings(secret))

    with TestClient(
        http_app(server, server_settings), base_url=BASE_URL, follow_redirects=False
    ) as http:
        response = http.post(
            "/token",
            data=code_grant(http),
            headers=basic(f"{CLIENT_ID}:{secret.replace('~', '%7E')}"),
        )

    assert response.status_code == 200


def test_tokens_survive_a_restart(
    http: TestClient,
    server_settings: ServerSettings,
    *,
    auth_settings: ClientAuthSettings,
    upstream_settings: UpstreamSettings,
    space: FakeSpace,
) -> None:
    tokens = sign_in(http)
    restarted = build_server(
        upstream_settings,
        space.transport(),
        auth=auth_settings,
    )

    with TestClient(http_app(restarted, server_settings), base_url=BASE_URL) as other:
        assert ping(other, str(tokens["access_token"])) == 200


@pytest.mark.parametrize(
    "headers",
    [pytest.param(basic(f"{CLIENT_ID}:{CLIENT_SECRET}"), id="basic"), pytest.param({}, id="form")],
)
def test_refuses_a_token_request_longer_than_one_ever_is(
    http: TestClient, headers: dict[str, str]
) -> None:
    response = http.post(
        "/token",
        content="grant_type=authorization_code&code=" + "a" * 20_000,
        headers={"Content-Type": "application/x-www-form-urlencoded", **headers},
    )

    assert response.status_code == 413
    assert JSON.validate_json(response.content)["error"] == "invalid_request"
