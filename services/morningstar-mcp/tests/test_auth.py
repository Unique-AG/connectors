"""The sign-in and the proxy, end to end over HTTP: a client registers, its user signs in with
their Morningstar username and password, and each call it makes with the token reaches
Morningstar's MCP server with that user's Morningstar token.
"""

import asyncio
import base64
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import hashlib
import json
import logging
from pathlib import Path
import re
import time
from typing import cast, override

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from fastmcp.server.http import StarletteWithLifespan
import httpx2
from mcp_configs import LoggingSettings
from mcp_configs import ServerSettings
from pydantic import SecretStr
import pytest
from sqlalchemy import text

from morningstar_mcp.mcp import http_app
from morningstar_mcp.mcp.auth import CredentialsAuthProvider
from morningstar_mcp.mcp.auth import UpstreamTokens
from morningstar_mcp.persistence import Persistence
from morningstar_mcp.shared import UpstreamCredentials
from morningstar_mcp.shared import UpstreamToken
from morningstar_mcp.shared import UserSignIn
from morningstar_mcp.telemetry import init_telemetry
from morningstar_mcp.upstream import UpstreamSettings
from tests.fake_morningstar import FakeMorningstar
from tests.fake_morningstar import MCP_HOST
from tests.fake_morningstar import running
from tests.fake_morningstar import token_of
from tests.fake_morningstar import USERS
from tests.fake_morningstar import WITHOUT_MCP
from tests.offline_server import build_server
from tests.offline_server import HOSTED_CLIENT_HOST
from tests.offline_server import open_fake_persistence

REDIRECT_URI = "http://localhost:6274/callback"
VERIFIER = "v" * 64
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
)
HOUR = 60 * 60


@pytest.fixture
def morningstar() -> FakeMorningstar:
    return FakeMorningstar()


def app_for(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    transport: httpx2.AsyncBaseTransport,
    store_password: bool = False,
) -> StarletteWithLifespan:
    server = build_server(upstream_settings, persistence, transport, store_password=store_password)
    return http_app(server, server_settings)


@pytest.fixture
def app(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
) -> StarletteWithLifespan:
    return app_for(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        transport=morningstar,
    )


@pytest.fixture
def app_keeping_passwords(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
) -> StarletteWithLifespan:
    return app_for(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        transport=morningstar,
        store_password=True,
    )


@asynccontextmanager
async def serving(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> AsyncGenerator[httpx2.AsyncClient]:
    """A client of the running app, with Morningstar running behind it. Entered in the test
    itself: the app's lifespan has to end in the task it started in.
    """
    async with (
        running(morningstar),
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=server_settings.base_url
        ) as http,
    ):
        yield http


async def register(client: httpx2.AsyncClient) -> str:
    response = await register_with(client, REDIRECT_URI)
    assert response.status_code == 201, response.text
    return cast(dict[str, str], response.json())["client_id"]


async def register_with(client: httpx2.AsyncClient, redirect_uri: str) -> httpx2.Response:
    return await client.post(
        "/register",
        json={
            "redirect_uris": [redirect_uri],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
    )


async def ping(client: httpx2.AsyncClient, access_token: object) -> httpx2.Response:
    return await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {access_token}",
        },
    )


def refresh(tokens: dict[str, str | int], refresh_token: object) -> dict[str, object]:
    return {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": tokens["client_id"],
    }


async def sign_in_form(client: httpx2.AsyncClient, client_id: str) -> tuple[str, httpx2.Response]:
    """Starts an authorization and opens the sign-in page it leads to: its request id and the
    page.
    """
    authorize = await client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "state": "state-1",
        },
    )
    assert authorize.status_code == 302, authorize.text
    location = httpx2.URL(authorize.headers["location"])
    assert location.path == "/sign-in"
    request_id = location.params["request_id"]
    page = await client.get("/sign-in", params={"request_id": request_id})
    assert page.status_code == 200
    return request_id, page


def csrf_token_of(page: httpx2.Response) -> str:
    """Each form the page shows carries a new token, set in its cookie too."""
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
    assert token is not None
    return token.group(1)


async def submit(
    client: httpx2.AsyncClient, request_id: str, csrf_token: str, *, username: str, password: str
) -> httpx2.Response:
    return await client.post(
        "/sign-in",
        data={
            "request_id": request_id,
            "csrf_token": csrf_token,
            "username": username,
            "password": password,
        },
    )


async def sign_in(client: httpx2.AsyncClient, username: str) -> dict[str, str | int]:
    """The token response the client gets once `username` signs in, with its client id."""
    client_id = await register(client)
    request_id, page = await sign_in_form(client, client_id)
    signed_in = await submit(
        client, request_id, csrf_token_of(page), username=username, password=USERS[username]
    )
    assert signed_in.status_code == 302, signed_in.text
    callback = httpx2.URL(signed_in.headers["location"]).params
    assert callback["state"] == "state-1"
    tokens = await client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": callback["code"],
            "redirect_uri": REDIRECT_URI,
            "client_id": client_id,
            "code_verifier": VERIFIER,
        },
    )
    assert tokens.status_code == 200, tokens.text
    return {**cast(dict[str, str | int], tokens.json()), "client_id": client_id}


def over_asgi(app: StarletteWithLifespan, access_token: object) -> StreamableHttpTransport:
    def http(
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
        *,
        follow_redirects: bool = False,
    ) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            headers=headers,
            timeout=timeout,
            auth=auth,
            follow_redirects=follow_redirects,
        )

    return StreamableHttpTransport(
        "http://127.0.0.1:8000/mcp", auth=cast(str, access_token), httpx_client_factory=http
    )


async def call_whoami(app: StarletteWithLifespan, access_token: object) -> str:
    """Calls Morningstar's `whoami` through this MCP, which answers with the Morningstar user
    whose token reached it.
    """
    async with Client(over_asgi(app, access_token)) as mcp:
        result = await mcp.call_tool("whoami", {})
    return cast(str, result.data)


async def test_each_call_reaches_morningstar_with_its_users_token(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        ada = await sign_in(client, "ada")
        grace = await sign_in(client, "grace")

        callers = [
            await call_whoami(app, ada["access_token"]),
            await call_whoami(app, grace["access_token"]),
            await call_whoami(app, ada["access_token"]),
        ]

    assert callers == ["ada", "grace", "ada"]


async def test_the_server_lists_morningstars_tools(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        ada = await sign_in(client, "ada")
        async with Client(over_asgi(app, ada["access_token"])) as mcp:
            tools = await mcp.list_tools()

    assert sorted(tool.name for tool in tools) == ["confirm_order", "whoami"]


async def test_without_kept_passwords_the_token_ends_before_morningstars_with_no_refresh(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")

    assert "refresh_token" not in tokens
    assert HOUR - 60 - 5 <= cast(int, tokens["expires_in"]) <= HOUR - 60


async def test_without_kept_passwords_the_next_call_after_the_hour_is_refused(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        later = time.time() + HOUR - 30
        monkeypatch.setattr(time, "time", lambda: later)

        response = await ping(client, tokens["access_token"])

    assert response.status_code == 401


async def test_without_kept_passwords_no_password_is_stored(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        caller = await call_whoami(app, tokens["access_token"])

    assert caller == "ada"
    record = await persistence.auth.get_token_by_access_hash(
        hashlib.sha256(cast(str, tokens["access_token"]).encode()).hexdigest()
    )
    assert record is not None
    sign_in_kept = await persistence.auth.get_sign_in(record.subject)
    assert sign_in_kept is not None
    assert sign_in_kept.password is None


async def test_a_kept_password_fetches_the_next_token_once_the_last_one_ends(
    *,
    app_keeping_passwords: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    async with serving(app_keeping_passwords, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        await expire_morningstar_token(persistence, cast(str, tokens["access_token"]))
        requests_before = morningstar.token_requests

        caller = await call_whoami(app_keeping_passwords, tokens["access_token"])

    assert caller == "ada"
    assert morningstar.token_requests == requests_before + 1
    assert isinstance(tokens["refresh_token"], str)


async def test_a_password_morningstar_no_longer_takes_signs_the_user_out(
    *,
    app_keeping_passwords: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    async with serving(app_keeping_passwords, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        await expire_morningstar_token(persistence, cast(str, tokens["access_token"]))
        morningstar.passwords["ada"] = "changed"

        with pytest.raises(ToolError, match="Sign in to this MCP again"):
            await call_whoami(app_keeping_passwords, tokens["access_token"])
        refreshed = await client.post("/token", data=refresh(tokens, tokens["refresh_token"]))

    assert (refreshed.status_code, refreshed.json()["error"]) == (401, "invalid_grant")


async def subject_of(persistence: Persistence, access_token: object) -> str:
    record = await persistence.auth.get_token_by_access_hash(
        hashlib.sha256(cast(str, access_token).encode()).hexdigest()
    )
    assert record is not None
    return record.subject


async def expire_morningstar_token(persistence: Persistence, access_token: str) -> None:
    await keep_morningstar_token(persistence, access_token, value="expired", expires_at=0)


async def keep_morningstar_token(
    persistence: Persistence, access_token: str, *, value: str, expires_at: float
) -> None:
    kept = await persistence.auth.get_sign_in(await subject_of(persistence, access_token))
    assert kept is not None
    token = UpstreamToken(value=SecretStr(value), expires_at=expires_at)
    await persistence.auth.save_sign_in(kept.model_copy(update={"token": token}), now=0)


async def test_wrong_credentials_are_refused_and_counted(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        request_id, page = await sign_in_form(client, await register(client))

        refused: list[httpx2.Response] = []
        csrf_token = csrf_token_of(page)
        for _ in range(3):
            refused.append(
                await submit(client, request_id, csrf_token, username="ada", password="wrong")
            )
            csrf_token = csrf_token_of(refused[-1])
        throttled = await submit(client, request_id, csrf_token, username="ada", password="s3cret")

    assert [response.status_code for response in refused] == [401, 401, 401]
    assert "Wrong username or password." in refused[0].text
    assert throttled.status_code == 429


async def test_an_account_without_mcp_access_is_told_so_and_not_signed_in(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        request_id, page = await sign_in_form(client, await register(client))

        response = await submit(
            client,
            request_id,
            csrf_token_of(page),
            username=WITHOUT_MCP,
            password=USERS[WITHOUT_MCP],
        )

    assert response.status_code == 403
    assert "no access to its MCP server" in response.text


@pytest.mark.parametrize(
    ("store_password", "note"),
    [(False, "Your password is not kept."), (True, "Your password is kept encrypted")],
)
async def test_the_sign_in_page_says_whether_the_password_is_kept(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    store_password: bool,
    note: str,
) -> None:
    app = app_for(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        transport=morningstar,
        store_password=store_password,
    )
    async with serving(app, server_settings, morningstar) as client:
        _, page = await sign_in_form(client, await register(client))

    assert note in page.text


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(302, headers={"Location": "/login"}),
        httpx2.Response(500),
        httpx2.Response(200, html="<html>Sign in</html>"),
    ],
    ids=["a redirect to a login page", "a server error", "a login page"],
)
async def test_a_morningstar_answer_that_is_neither_yes_nor_no_signs_nobody_in(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    answer: httpx2.Response,
) -> None:
    app = app_for(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        transport=httpx2.MockTransport(lambda _request: answer),
    )
    async with serving(app, server_settings, morningstar) as client:
        request_id, page = await sign_in_form(client, await register(client))

        response = await submit(
            client, request_id, csrf_token_of(page), username="ada", password="s3cret"
        )

    assert response.status_code == 503
    assert "The sign-in could not be checked." in response.text


async def test_a_form_without_its_csrf_cookie_is_refused(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        request_id, page = await sign_in_form(client, await register(client))
        client.cookies.clear()

        response = await submit(
            client, request_id, csrf_token_of(page), username="ada", password="s3cret"
        )

    assert response.status_code == 400
    assert "Your session expired" in response.text


async def test_an_unknown_sign_in_link_is_refused(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        response = await client.get("/sign-in", params={"request_id": "unknown"})

    assert response.status_code == 400
    assert "has expired" in response.text


async def test_a_call_without_a_token_is_refused(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        response = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Accept": "application/json, text/event-stream"},
        )

    assert response.status_code == 401


async def test_a_refresh_token_works_once_and_its_reuse_signs_the_user_out(
    app_keeping_passwords: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
) -> None:
    async with serving(app_keeping_passwords, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")

        rotated = await client.post("/token", data=refresh(tokens, tokens["refresh_token"]))
        reused = await client.post("/token", data=refresh(tokens, tokens["refresh_token"]))
        rotated_refresh_token = cast(dict[str, str], rotated.json())["refresh_token"]
        after_reuse = await client.post("/token", data=refresh(tokens, rotated_refresh_token))

    assert rotated.status_code == 200
    assert (reused.status_code, reused.json()["error"]) == (401, "invalid_grant")
    assert (after_reuse.status_code, after_reuse.json()["error"]) == (401, "invalid_grant")


@pytest.mark.parametrize(
    "redirect_uri",
    [
        "https://attacker.example/callback",
        f"http://{HOSTED_CLIENT_HOST}/callback",
        f"https://{HOSTED_CLIENT_HOST}/callback#fragment",
    ],
    ids=["a host off the allowlist", "plain http off loopback", "a fragment"],
)
async def test_a_client_cannot_register_a_callback_off_the_allowlist(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    redirect_uri: str,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        response = await register_with(client, redirect_uri)

    assert (response.status_code, response.json()["error"]) == (400, "invalid_redirect_uri")


async def test_a_hosted_client_on_the_allowlist_registers(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        response = await register_with(client, f"https://{HOSTED_CLIENT_HOST}/api/mcp/callback")

    assert response.status_code == 201


async def test_a_sign_in_that_can_no_longer_be_read_sends_the_user_back_to_sign_in(
    *,
    app_keeping_passwords: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    """Such as after a new encryption key: the tool says so, and the client's next request gets
    the 401 that makes it sign in again, rather than refreshing into the same error.
    """
    async with serving(app_keeping_passwords, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        async with persistence.database.begin() as session:
            await session.execute(text("UPDATE mcp_auth_credentials SET sealed = 'other-key'"))

        with pytest.raises(ToolError, match="Sign in to this MCP again"):
            await call_whoami(app_keeping_passwords, tokens["access_token"])
        next_request = await ping(client, tokens["access_token"])
        refreshed = await client.post("/token", data=refresh(tokens, tokens["refresh_token"]))

    assert next_request.status_code == 401
    assert (refreshed.status_code, refreshed.json()["error"]) == (401, "invalid_grant")


async def test_a_password_kept_before_store_password_was_turned_off_is_not_used(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        subject = await subject_of(persistence, tokens["access_token"])
        kept = await persistence.auth.get_sign_in(subject)
        assert kept is not None
        await persistence.auth.save_sign_in(
            kept.model_copy(
                update={
                    "password": SecretStr(USERS["ada"]),
                    "token": UpstreamToken(value=SecretStr("expired"), expires_at=0),
                }
            ),
            now=0,
        )
        requests_before = morningstar.token_requests

        with pytest.raises(ToolError, match="Sign in to this MCP again"):
            await call_whoami(app, tokens["access_token"])

    assert morningstar.token_requests == requests_before
    assert await persistence.auth.get_sign_in(subject) is None


async def test_a_refresh_signs_out_a_user_whose_kept_password_morningstar_no_longer_takes(
    *,
    app_keeping_passwords: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    async with serving(app_keeping_passwords, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        subject = await subject_of(persistence, tokens["access_token"])
        await expire_morningstar_token(persistence, cast(str, tokens["access_token"]))
        morningstar.passwords["ada"] = "changed"

        refreshed = await client.post("/token", data=refresh(tokens, tokens["refresh_token"]))

    assert (refreshed.status_code, refreshed.json()["error"]) == (401, "invalid_grant")
    assert await persistence.auth.get_sign_in(subject) is None


async def test_a_refresh_renews_an_ended_morningstar_token_with_the_kept_password(
    *,
    app_keeping_passwords: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    async with serving(app_keeping_passwords, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        await expire_morningstar_token(persistence, cast(str, tokens["access_token"]))

        refreshed = await client.post("/token", data=refresh(tokens, tokens["refresh_token"]))
        caller = await call_whoami(
            app_keeping_passwords, cast(dict[str, str], refreshed.json())["access_token"]
        )

    assert refreshed.status_code == 200
    assert caller == "ada"


async def test_a_refresh_token_from_before_passwords_stopped_being_kept_is_refused(
    *,
    persistence: Persistence,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    app_keeping_passwords: StarletteWithLifespan,
    app: StarletteWithLifespan,
) -> None:
    async with serving(app_keeping_passwords, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
    subject = await subject_of(persistence, tokens["access_token"])

    async with serving(app, server_settings, morningstar) as client:
        refreshed = await client.post("/token", data=refresh(tokens, tokens["refresh_token"]))
        next_request = await ping(client, tokens["access_token"])

    assert (refreshed.status_code, refreshed.json()["error"]) == (401, "invalid_grant")
    assert next_request.status_code == 401
    assert await persistence.auth.get_sign_in(subject) is None


async def test_concurrent_wrong_passwords_reach_morningstar_no_more_than_the_limit_allows(
    *,
    upstream_settings: UpstreamSettings,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    tmp_path: Path,
) -> None:
    async with open_fake_persistence(tmp_path / "auth.db") as persistence:
        app = app_for(
            upstream_settings=upstream_settings,
            persistence=persistence,
            server_settings=server_settings,
            transport=morningstar,
        )
        async with serving(app, server_settings, morningstar) as client:
            client_id = await register(client)
            forms = [await sign_in_form(client, client_id) for _ in range(8)]
            requests_before = morningstar.token_requests

            responses = await asyncio.gather(
                *(
                    submit(
                        client, request_id, csrf_token_of(page), username="ada", password="wrong"
                    )
                    for request_id, page in forms
                )
            )

        reached = morningstar.token_requests - requests_before
        statuses = sorted(response.status_code for response in responses)
        assert reached == 3
        assert statuses == [401] * 3 + [429] * 5


async def authorize(
    client: httpx2.AsyncClient, client_id: str, *, redirect_uri: str = REDIRECT_URI, **extra: str
) -> httpx2.Response:
    return await client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "state": "state-1",
            **extra,
        },
    )


async def exchange(client: httpx2.AsyncClient, client_id: str, code: str) -> httpx2.Response:
    return await client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": client_id,
            "code_verifier": VERIFIER,
        },
    )


async def test_the_server_passes_on_morningstars_tools_resources_and_prompts(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        ada = await sign_in(client, "ada")
        async with Client(over_asgi(app, ada["access_token"])) as mcp:
            tools = await mcp.list_tools()
            resources = await mcp.list_resources()
            templates = await mcp.list_resource_templates()
            prompts = await mcp.list_prompts()

    assert sorted(tool.name for tool in tools) == ["confirm_order", "whoami"]
    assert [str(resource.uri) for resource in resources] == ["morningstar://watchlist"]
    assert [template.uri_template for template in templates] == ["morningstar://funds/{fund_id}"]
    assert [prompt.name for prompt in prompts] == ["compare_funds"]


async def read_as(app: StarletteWithLifespan, access_token: object) -> list[str]:
    """What a user reads through this MCP: a resource, a templated one and a prompt, each of
    which names the Morningstar user whose token reached it.
    """
    async with Client(over_asgi(app, access_token)) as mcp:
        watchlist = await mcp.read_resource("morningstar://watchlist")
        fund = await mcp.read_resource("morningstar://funds/F0GBR04SX9")
        prompt = await mcp.get_prompt("compare_funds", {"first": "A", "second": "B"})
    texts = [cast(str, getattr(content, "text", "")) for content in [*watchlist, *fund]]
    return [*texts, cast(str, getattr(prompt.messages[0].content, "text", ""))]


async def test_each_resource_and_prompt_reaches_morningstar_with_its_users_token(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        ada = await sign_in(client, "ada")
        grace = await sign_in(client, "grace")

        read = await asyncio.gather(
            read_as(app, ada["access_token"]),
            read_as(app, grace["access_token"]),
            read_as(app, ada["access_token"]),
        )

    expected = {
        name: [
            f"Watchlist of {name}",
            f"Fund F0GBR04SX9 for {name}",
            f"{name} compares A with B.",
        ]
        for name in ("ada", "grace")
    }
    assert read == [expected["ada"], expected["grace"], expected["ada"]]


@pytest.mark.parametrize(
    "request_name",
    ["read_resource", "read_resource_template", "get_prompt", "list_resources", "list_prompts"],
)
async def test_a_resource_or_prompt_after_the_sign_in_ended_says_to_sign_in_again(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
    request_name: str,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        await expire_morningstar_token(persistence, cast(str, tokens["access_token"]))

        with pytest.raises(Exception, match="Sign in to this MCP again"):
            async with Client(over_asgi(app, tokens["access_token"])) as mcp:
                match request_name:
                    case "read_resource":
                        await mcp.read_resource("morningstar://watchlist")
                    case "read_resource_template":
                        await mcp.read_resource("morningstar://funds/F0GBR04SX9")
                    case "get_prompt":
                        await mcp.get_prompt("compare_funds", {"first": "A", "second": "B"})
                    case "list_resources":
                        await mcp.list_resources()
                    case _:
                        await mcp.list_prompts()
        next_request = await ping(client, tokens["access_token"])

    assert next_request.status_code == 401


async def test_a_token_morningstar_refuses_is_renewed_with_the_kept_password(
    *,
    app_keeping_passwords: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    async with serving(app_keeping_passwords, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        access_token = cast(str, tokens["access_token"])
        await keep_morningstar_token(
            persistence, access_token, value="token-of-nobody", expires_at=time.time() + HOUR
        )

        caller = await call_whoami(app_keeping_passwords, access_token)
        kept = await persistence.auth.get_sign_in(await subject_of(persistence, access_token))

    assert caller == "ada"
    assert kept is not None
    assert kept.token.value.get_secret_value() == token_of("ada")


async def test_a_token_morningstar_refuses_without_a_kept_password_signs_the_user_out(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        access_token = cast(str, tokens["access_token"])
        await keep_morningstar_token(
            persistence, access_token, value="token-of-nobody", expires_at=time.time() + HOUR
        )

        with pytest.raises(ToolError, match="Sign in to this MCP again"):
            await call_whoami(app, access_token)
        next_request = await ping(client, access_token)

    assert next_request.status_code == 401


async def test_a_tool_list_after_the_sign_in_ended_says_to_sign_in_again(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        await expire_morningstar_token(persistence, cast(str, tokens["access_token"]))

        with pytest.raises(Exception, match="Sign in to this MCP again"):
            async with Client(over_asgi(app, tokens["access_token"])) as mcp:
                await mcp.list_tools()


async def test_a_public_client_revokes_its_token_without_a_client_secret(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")

        revoked = await client.post(
            "/revoke", data={"token": tokens["access_token"], "client_id": tokens["client_id"]}
        )
        next_request = await ping(client, tokens["access_token"])

    assert revoked.status_code == 200
    assert next_request.status_code == 401


async def test_a_replayed_code_revokes_the_tokens_its_first_exchange_issued(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        client_id = await register(client)
        request_id, page = await sign_in_form(client, client_id)
        signed_in = await submit(
            client, request_id, csrf_token_of(page), username="ada", password=USERS["ada"]
        )
        code = httpx2.URL(signed_in.headers["location"]).params["code"]
        first = await exchange(client, client_id, code)
        replayed = await exchange(client, client_id, code)
        after_replay = await ping(client, cast(dict[str, str], first.json())["access_token"])

    assert first.status_code == 200
    assert replayed.json()["error"] == "invalid_grant"
    assert after_replay.status_code == 401


async def test_the_sign_in_page_names_the_client_and_where_its_access_goes(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    callback = f"https://{HOSTED_CLIENT_HOST}/api/mcp/auth_callback"
    async with serving(app, server_settings, morningstar) as client:
        registered = await client.post(
            "/register",
            json={
                "redirect_uris": [callback],
                "client_name": "Example Chat",
                "token_endpoint_auth_method": "none",
            },
        )
        started = await authorize(
            client, cast(dict[str, str], registered.json())["client_id"], redirect_uri=callback
        )
        page = await client.get(started.headers["location"])

    assert "“<bdi>Example Chat</bdi>” asks to use your Morningstar account" in page.text
    assert f"<strong><bdi>{HOSTED_CLIENT_HOST}</bdi></strong>" in page.text


async def test_the_sign_in_page_and_its_redirect_keep_out_of_caches_frames_and_scripts(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        request_id, page = await sign_in_form(client, await register(client))
        signed_in = await submit(
            client, request_id, csrf_token_of(page), username="ada", password=USERS["ada"]
        )

    assert page.headers["referrer-policy"] == "same-origin"
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert signed_in.status_code == 302
    assert signed_in.headers["cache-control"] == "no-store"
    assert signed_in.headers["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize(
    ("username", "password"),
    [("ada:s3", "cret"), ("ada\u0007", "s3cret"), ("ada", "p" * 1025)],
    ids=["a colon in the username", "a control character", "a password over 1024"],
)
async def test_a_form_morningstar_could_misread_never_reaches_it(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    username: str,
    password: str,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        request_id, page = await sign_in_form(client, await register(client))
        requests_before = morningstar.token_requests

        response = await submit(
            client, request_id, csrf_token_of(page), username=username, password=password
        )

    assert response.status_code == 400
    assert morningstar.token_requests == requests_before


class RefusesWith400(FakeMorningstar):
    """Answers a wrong password with a 400 rather than a 401."""

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await super().handle_async_request(request)
        if request.url.path == "/token/oauth" and response.status_code == 401:
            return httpx2.Response(400, json={"error": "invalid_grant"})
        return response


async def test_a_refusal_with_another_status_still_counts_as_a_failed_sign_in(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
) -> None:
    morningstar = RefusesWith400()
    app = app_for(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        transport=morningstar,
    )
    async with serving(app, server_settings, morningstar) as client:
        request_id, page = await sign_in_form(client, await register(client))
        statuses: list[int] = []
        csrf_token = csrf_token_of(page)
        for attempt in range(5):
            response = await submit(
                client, request_id, csrf_token, username="ada", password=f"guess-{attempt}"
            )
            statuses.append(response.status_code)
            csrf_token = csrf_token_of(response)

    assert statuses == [503, 503, 503, 429, 429]
    assert morningstar.token_requests == 3


@pytest.mark.parametrize(
    "registration",
    [
        {"redirect_uris": [f"{REDIRECT_URI}/{n}" for n in range(11)]},
        {"redirect_uris": None},
        {"redirect_uris": [REDIRECT_URI], "client_name": "x" * 20_000},
    ],
    ids=["eleven redirect URIs", "no redirect URI", "metadata over 16 KiB"],
)
async def test_a_registration_too_large_to_keep_is_refused(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    registration: dict[str, object],
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        response = await client.post(
            "/register", json={**registration, "token_endpoint_auth_method": "none"}
        )

    assert response.status_code == 400


async def test_an_authorization_with_an_overlong_state_is_refused(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        response = await authorize(client, await register(client), state="s" * 2049)

    location = httpx2.URL(response.headers["location"])
    assert location.path == "/callback"
    assert location.params["error"] == "invalid_request"


async def test_the_purge_keeps_a_user_signed_in_whose_refresh_runs_while_it_does(
    *,
    upstream_settings: UpstreamSettings,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The purge runs while the refresh waits on Morningstar for the next token."""
    server = build_server(upstream_settings, persistence, morningstar, store_password=True)
    app = http_app(server, server_settings)
    provider = cast(CredentialsAuthProvider, server.auth)
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        await expire_morningstar_token(persistence, cast(str, tokens["access_token"]))
        later = time.time() + 600
        monkeypatch.setattr(time, "time", lambda: later)
        handle = morningstar.handle_async_request
        purges: list[str] = []

        async def purging_first(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/token/oauth":
                await provider.purge()
                purges.append(request.url.path)
            return await handle(request)

        monkeypatch.setattr(morningstar, "handle_async_request", purging_first)
        refreshed = await client.post("/token", data=refresh(tokens, tokens["refresh_token"]))
        caller = await call_whoami(app, cast(dict[str, str], refreshed.json())["access_token"])

    assert purges == ["/token/oauth"]
    assert refreshed.status_code == 200
    assert caller == "ada"


async def test_a_callback_host_taken_off_the_allowlist_receives_no_more_codes(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
) -> None:
    callback = "https://hub.example.com/callback"
    before = http_app(
        build_server(
            upstream_settings,
            persistence,
            morningstar,
            redirect_hosts=(HOSTED_CLIENT_HOST, "hub.example.com"),
        ),
        server_settings,
    )
    after = http_app(build_server(upstream_settings, persistence, morningstar), server_settings)
    async with serving(before, server_settings, morningstar) as client:
        registered = await register_with(client, callback)
        client_id = cast(dict[str, str], registered.json())["client_id"]
        started = await authorize(client, client_id, redirect_uri=callback)
    async with serving(after, server_settings, morningstar) as client:
        page = await client.get(started.headers["location"])
        authorized = await authorize(client, client_id, redirect_uri=callback)

    assert (registered.status_code, started.status_code) == (201, 302)
    assert page.status_code == 400
    assert authorized.status_code == 400
    assert "location" not in authorized.headers


async def test_a_client_name_cannot_rewrite_where_the_page_says_access_goes(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        registered = await client.post(
            "/register",
            json={
                "redirect_uris": [REDIRECT_URI],
                "client_name": "Example\u202eChat\u2066",
                "token_endpoint_auth_method": "none",
            },
        )
        started = await authorize(client, cast(dict[str, str], registered.json())["client_id"])
        page = await client.get(started.headers["location"])

    assert "<bdi>Example Chat</bdi>" in page.text
    assert "\u202e" not in page.text
    assert "\u2066" not in page.text


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("state", "state\x00"),
        ("resource", "https://example.com/\x00"),
        ("code_challenge", "c" * 129),
    ],
    ids=["a NUL in the state", "a NUL in the resource", "a code challenge over 128"],
)
async def test_an_authorization_the_store_cannot_keep_is_refused(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    name: str,
    value: str,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        response = await authorize(client, await register(client), **{name: value})

    assert httpx2.URL(response.headers["location"]).params["error"] == "invalid_request"


async def test_a_nul_in_a_lookup_finds_nothing(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        client_id = await register(client)
        page = await client.get("/sign-in", params={"request_id": "request\x00"})
        form = await client.post(
            "/sign-in", data={"request_id": "request\x00", "username": "ada", "password": "x"}
        )
        unknown_client = await authorize(client, f"{client_id}\x00")
        code = await exchange(client, client_id, "code\x00")

    assert (page.status_code, form.status_code, unknown_client.status_code) == (400, 400, 400)
    assert code.json()["error"] == "invalid_grant"


@pytest.mark.parametrize("path", ["/sign-in", "/revoke"])
async def test_a_form_too_large_for_its_fields_is_refused_unread(
    *,
    app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    path: str,
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        response = await client.post(path, data={"token": "t" * 20_000})

    assert response.status_code == 413


class LosesMcpAccess(FakeMorningstar):
    """Still swaps the password for a token, but its MCP server refuses every token once
    `mcp_access` is off, as for an account whose MCP access was turned off.
    """

    def __init__(self) -> None:
        super().__init__()
        self.mcp_access: bool = True

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.host == MCP_HOST and not self.mcp_access:
            return httpx2.Response(403)
        return await super().handle_async_request(request)


async def test_a_kept_password_whose_new_token_is_refused_too_signs_the_user_out(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
) -> None:
    morningstar = LosesMcpAccess()
    app = app_for(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        transport=morningstar,
        store_password=True,
    )
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        morningstar.mcp_access = False
        requests_before = morningstar.token_requests

        with pytest.raises(ToolError, match="Sign in to this MCP again"):
            await call_whoami(app, tokens["access_token"])
        next_request = await ping(client, tokens["access_token"])

    assert morningstar.token_requests - requests_before == 1
    assert next_request.status_code == 401


class Fails(FakeMorningstar):
    """Fails each request of `method` with text that names the user, as `answer` builds it."""

    def __init__(self, method: str, answer: str) -> None:
        super().__init__()
        self._method: str = method
        self._answer: str = answer

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.host == MCP_HOST and request.method == "POST":
            body = cast(dict[str, object], json.loads(await request.aread()))
            if body.get("method") == self._method:
                return _failed(self._answer, body.get("id"))
        return await super().handle_async_request(request)


def _failed(answer: str, request_id: object) -> httpx2.Response:
    if answer == "error":
        error = {"code": -32603, "message": "Nothing for LEAK-SENTINEL ada@example.com"}
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": request_id, "error": error})
    return httpx2.Response(200, headers={"content-type": "text/LEAK-SENTINEL"}, content=b"<p/>")


def failing_app(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
) -> StarletteWithLifespan:
    init_telemetry(LoggingSettings())
    return app_for(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        transport=morningstar,
    )


def leaked(caplog: pytest.LogCaptureFixture, secret: str) -> list[str]:
    """The log lines that quote `secret`, but for the shared telemetry's: it logs what a caller
    asks for, which is deferred to a change of the shared package.
    """
    return [
        record.getMessage()
        for record in caplog.records
        if secret in record.getMessage() and not record.name.startswith("mcp_observability")
    ]


@pytest.mark.parametrize("answer", ["error", "content type"])
@pytest.mark.parametrize(
    ("method", "what"),
    [
        ("tools/list", "tools"),
        ("resources/list", "resources"),
        ("resources/templates/list", "resource templates"),
        ("prompts/list", "prompts"),
    ],
)
async def test_a_list_morningstar_fails_reaches_the_client_as_an_error_of_our_words(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    caplog: pytest.LogCaptureFixture,
    answer: str,
    method: str,
    what: str,
) -> None:
    morningstar = Fails(method, answer)
    app = failing_app(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        morningstar=morningstar,
    )
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        with (
            caplog.at_level(logging.DEBUG),
            pytest.raises(Exception, match=f"could not list its {what}") as raised,
        ):
            async with Client(over_asgi(app, tokens["access_token"])) as mcp:
                match what:
                    case "tools":
                        await mcp.list_tools()
                    case "resources":
                        await mcp.list_resources()
                    case "resource templates":
                        await mcp.list_resource_templates()
                    case _:
                        await mcp.list_prompts()

    assert "LEAK-SENTINEL" not in str(raised.value)
    assert not leaked(caplog, "LEAK-SENTINEL")


async def test_a_failed_read_logs_neither_the_uri_nor_morningstars_text(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    morningstar = Fails("resources/read", "error")
    app = failing_app(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        morningstar=morningstar,
    )
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        with caplog.at_level(logging.DEBUG), pytest.raises(Exception, match="LEAK-SENTINEL"):
            async with Client(over_asgi(app, tokens["access_token"])) as mcp:
                await mcp.read_resource("morningstar://funds/URI-SENTINEL")

    assert not leaked(caplog, "URI-SENTINEL")
    assert not leaked(caplog, "LEAK-SENTINEL")


@pytest.fixture
def stateful_app(
    *,
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
) -> StarletteWithLifespan:
    server = build_server(upstream_settings, persistence, morningstar)
    return http_app(server, server_settings, stateful=True)


async def rpc(
    client: httpx2.AsyncClient,
    access_token: object,
    body: dict[str, object],
    *,
    session: str | None = None,
) -> httpx2.Response:
    return await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", **body},
        headers={
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {access_token}",
            "MCP-Protocol-Version": "2025-11-25",
            **({"mcp-session-id": session} if session else {}),
        },
    )


async def open_session(client: httpx2.AsyncClient, access_token: object) -> str:
    opened = await rpc(
        client,
        access_token,
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        },
    )
    session = opened.headers["mcp-session-id"]
    await rpc(client, access_token, {"method": "notifications/initialized"}, session=session)
    return session


async def test_a_stateful_session_acts_only_for_the_user_who_opened_it(
    stateful_app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
) -> None:
    async with serving(stateful_app, server_settings, morningstar) as client:
        ada = await sign_in(client, "ada")
        grace = await sign_in(client, "grace")
        session = await open_session(client, ada["access_token"])

        own = await rpc(
            client,
            ada["access_token"],
            {"id": 2, "method": "tools/call", "params": {"name": "whoami", "arguments": {}}},
            session=session,
        )
        borrowed = await rpc(
            client,
            grace["access_token"],
            {"id": 3, "method": "tools/call", "params": {"name": "whoami", "arguments": {}}},
            session=session,
        )

    assert own.status_code == 200
    assert '"text":"ada"' in own.text
    assert borrowed.status_code == 404
    assert "ada" not in borrowed.text


async def test_each_stateful_call_reaches_morningstar_with_its_users_token(
    stateful_app: StarletteWithLifespan,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
) -> None:
    async with serving(stateful_app, server_settings, morningstar) as client:
        ada = await sign_in(client, "ada")
        grace = await sign_in(client, "grace")

        callers = await asyncio.gather(
            call_whoami(stateful_app, ada["access_token"]),
            call_whoami(stateful_app, grace["access_token"]),
            call_whoami(stateful_app, ada["access_token"]),
        )
        read = await read_as(stateful_app, grace["access_token"])

    assert callers == ["ada", "grace", "ada"]
    assert read == ["Watchlist of grace", "Fund F0GBR04SX9 for grace", "grace compares A with B."]


async def test_a_csrf_token_that_is_not_ascii_is_refused_as_a_mismatch(
    app: StarletteWithLifespan, server_settings: ServerSettings, morningstar: FakeMorningstar
) -> None:
    async with serving(app, server_settings, morningstar) as client:
        request_id, _ = await sign_in_form(client, await register(client))

        response = await submit(client, request_id, "töken", username="ada", password="s3cret")

    assert response.status_code == 400
    assert "Your session expired" in response.text


async def test_a_refresh_token_that_ends_while_morningstar_renews_is_refused(
    *,
    upstream_settings: UpstreamSettings,
    server_settings: ServerSettings,
    morningstar: FakeMorningstar,
    persistence: Persistence,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_for(
        upstream_settings=upstream_settings,
        persistence=persistence,
        server_settings=server_settings,
        transport=morningstar,
        store_password=True,
    )
    async with serving(app, server_settings, morningstar) as client:
        tokens = await sign_in(client, "ada")
        await expire_morningstar_token(persistence, cast(str, tokens["access_token"]))
        handle = morningstar.handle_async_request
        after_the_refresh_token = time.time() + 31 * 24 * HOUR

        async def slow_renewal(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/token/oauth":
                monkeypatch.setattr(time, "time", lambda: after_the_refresh_token)
            return await handle(request)

        monkeypatch.setattr(morningstar, "handle_async_request", slow_renewal)
        refreshed = await client.post("/token", data=refresh(tokens, tokens["refresh_token"]))

    assert refreshed.json() == {
        "error": "invalid_grant",
        "error_description": "Refresh token has expired",
    }


async def test_the_server_does_not_serve_until_its_first_purge_succeeds(
    app: StarletteWithLifespan, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing(_: CredentialsAuthProvider) -> None:
        raise RuntimeError("the database is unreachable")

    monkeypatch.setattr(CredentialsAuthProvider, "purge", failing)

    with pytest.raises(RuntimeError, match="unreachable"):
        async with app.router.lifespan_context(app):
            pass


@pytest.mark.parametrize("old_password_still_works", [True, False])
async def test_a_sign_in_made_while_a_renewal_waits_on_morningstar_stands(
    persistence: Persistence, old_password_still_works: bool
) -> None:
    """The user changes their password and signs in again while a renewal with the old one waits
    for Morningstar's answer.
    """
    store = persistence.auth
    expired = UpstreamToken(value=SecretStr("expired"), expires_at=0)
    subject = await store.save_sign_in(
        UserSignIn(username="ada", password=SecretStr("old-password"), token=expired), now=0
    )
    again = UserSignIn(
        username="ada",
        password=SecretStr("new-password"),
        token=UpstreamToken(value=SecretStr("token-of-ada"), expires_at=time.time() + HOUR),
    )

    async def fetch_token(_: UpstreamCredentials) -> UpstreamToken | None:
        await store.save_sign_in(again, now=time.time())
        if not old_password_still_works:
            return None
        return UpstreamToken(value=SecretStr("renewed"), expires_at=time.time() + HOUR)

    tokens = UpstreamTokens(lambda: store, fetch_token, store_password=True)

    current = await tokens.current(subject)
    kept = await store.get_sign_in(subject)

    assert current == again
    assert kept == again
