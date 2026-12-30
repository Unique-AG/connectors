import re
from collections.abc import AsyncGenerator
from collections.abc import Sequence
from contextlib import asynccontextmanager
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from typing import Literal
from urllib.parse import parse_qs
from urllib.parse import urlsplit

import httpx2
import pytest
from fastmcp import FastMCP
from fastmcp.server.auth import StaticTokenVerifier
from fastmcp.server.auth.cimd import CIMDDocument
from fastmcp.server.auth.cimd import CIMDFetcher
from fastmcp.server.auth.oauth_proxy.upstream import OAuthError
from fastmcp.server.auth.oidc_proxy import OIDCProxy
from key_value.aio.stores.memory import MemoryStore
from mcp.server.auth.provider import RefreshToken
from mcp.shared.auth import OAuthClientInformationFull
from mcp.shared.auth import OAuthMetadata
from mcp.shared.auth import OAuthToken
from mcp_configs import ZitadelSettings
from pydantic import AnyHttpUrl
from pydantic import SecretStr

from mcp_auth.zitadel import IdTokenVerifier
from mcp_auth.zitadel import create_zitadel_oidc_proxy

ISSUER = "https://zitadel.example.com"
BASE_URL = "http://127.0.0.1:8000"
REDIRECT_URI = "http://localhost:6274/callback"
ORG_SCOPE = "urn:zitadel:iam:org:id:org-1"
ORG_CLAIM = "urn:zitadel:iam:user:resourceowner:id"
IDENTITY = ["openid", "profile", "urn:zitadel:iam:user:resourceowner"]
DEFAULT = [
    "mcp:tools",
    "mcp:prompts",
    "mcp:resources",
    "mcp:resource-templates",
    "email",
    "offline_access",
]
TOKENS: dict[str, dict[str, object]] = {
    "match": {"client_id": "client", "scopes": [], "sub": "user-a", ORG_CLAIM: "org-1"},
    "other": {"client_id": "client", "scopes": [], "sub": "user-b", ORG_CLAIM: "org-2"},
    "none": {"client_id": "client", "scopes": [], "sub": "user-c"},
}
type Consent = bool | Literal["remember"]


def _zitadel(
    *, org_id: str | None = None, signing_key: str = "k" * 32, client_secret: str | None = None
) -> ZitadelSettings:
    return ZitadelSettings(
        base_url=AnyHttpUrl(ISSUER),
        client_id="mcp",
        client_secret=None if client_secret is None else SecretStr(client_secret),
        jwt_signing_key=SecretStr(signing_key),
        org_id=org_id,
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )


def _proxy(
    *,
    org_id: str | None = None,
    consent: Consent = False,
    scopes: Sequence[str] | None = None,
    extra_scopes: Sequence[str] = (),
) -> OIDCProxy:
    return create_zitadel_oidc_proxy(
        zitadel=_zitadel(org_id=org_id),
        base_url=BASE_URL,
        client_storage=MemoryStore(),
        encryption_salt=None,
        require_authorization_consent=consent,
        scopes=scopes,
        extra_scopes=extra_scopes,
    )


@pytest.fixture(autouse=True)
def zitadel_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    def get(url: str, **_: object) -> httpx2.Response:
        configuration = {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/oauth/v2/authorize",
            "token_endpoint": f"{ISSUER}/oauth/v2/token",
            "jwks_uri": f"{ISSUER}/oauth/v2/keys",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
        }
        return httpx2.Response(200, json=configuration, request=httpx2.Request("GET", url))

    monkeypatch.setattr(httpx2, "get", get)


@asynccontextmanager
async def _served(auth: OIDCProxy) -> AsyncGenerator[httpx2.AsyncClient]:
    app = FastMCP("test", auth=auth).http_app()
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=BASE_URL) as client,
    ):
        yield client


async def _register(client: httpx2.AsyncClient, scopes: Sequence[str]) -> httpx2.Response:
    return await client.post(
        "/register",
        json={
            "redirect_uris": [REDIRECT_URI],
            "token_endpoint_auth_method": "none",
            "scope": " ".join(scopes),
        },
    )


async def _authorize(client: httpx2.AsyncClient, client_id: str) -> httpx2.Response:
    return await client.get(
        "/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "code_challenge": "c" * 43,
            "code_challenge_method": "S256",
            "state": "state",
        },
    )


async def _client_id(client: httpx2.AsyncClient, auth: OIDCProxy) -> str:
    options = auth.client_registration_options
    assert options is not None
    registered = await _register(client, options.valid_scopes or [])
    assert registered.status_code == 201, registered.text
    information = OAuthClientInformationFull.model_validate_json(registered.content)
    assert information.client_id is not None
    return information.client_id


async def _asked_scopes(auth: OIDCProxy) -> list[str]:
    """The scopes the proxy sends Zitadel when a registered client starts a sign-in."""
    async with _served(auth) as client:
        response = await _authorize(client, await _client_id(client, auth))

    assert response.status_code == 302, response.text
    location = urlsplit(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == (
        f"{ISSUER}/oauth/v2/authorize"
    )
    return parse_qs(location.query)["scope"][0].split()


async def _supported_scopes(auth: OIDCProxy) -> list[str]:
    async with _served(auth) as client:
        metadata = await client.get("/.well-known/oauth-authorization-server")
    return OAuthMetadata.model_validate_json(metadata.content).scopes_supported or []


def _registrable(auth: OIDCProxy) -> list[str]:
    options = auth.client_registration_options
    assert options is not None
    return options.valid_scopes or []


async def test_the_identity_scopes_are_required_and_the_default_scopes_only_asked_for() -> None:
    auth = _proxy()

    assert auth.required_scopes == IDENTITY
    assert sorted(_registrable(auth)) == sorted([*IDENTITY, *DEFAULT])
    assert sorted(await _supported_scopes(auth)) == sorted([*IDENTITY, *DEFAULT])
    assert sorted(await _asked_scopes(auth)) == sorted([*IDENTITY, *DEFAULT])


async def test_an_org_id_is_asked_for_but_neither_required_nor_registrable() -> None:
    auth = _proxy(org_id="org-1")

    assert auth.required_scopes == IDENTITY
    assert ORG_SCOPE not in _registrable(auth)
    assert ORG_SCOPE not in await _supported_scopes(auth)
    assert ORG_SCOPE in await _asked_scopes(auth)


async def test_a_client_registers_the_registrable_scopes_but_not_the_org_scope() -> None:
    auth = _proxy(org_id="org-1")

    async with _served(auth) as client:
        allowed = await _register(client, _registrable(auth))
        refused = await _register(client, [*_registrable(auth), ORG_SCOPE])

    assert allowed.status_code == 201, allowed.text
    assert refused.status_code == 400
    assert refused.json()["error"] == "invalid_client_metadata"


async def test_scopes_replace_the_default_scopes_and_keep_the_identity_scopes() -> None:
    auth = _proxy(scopes=["email", "custom:read"])

    assert auth.required_scopes == IDENTITY
    assert _registrable(auth) == [*IDENTITY, "email", "custom:read"]
    assert await _asked_scopes(auth) == [*IDENTITY, "email", "custom:read"]


async def test_extra_scopes_are_added_to_the_default_scopes_without_being_required() -> None:
    auth = _proxy(extra_scopes=["custom:read"])

    assert auth.required_scopes == IDENTITY
    assert _registrable(auth) == [*IDENTITY, *DEFAULT, "custom:read"]
    assert "custom:read" in await _asked_scopes(auth)


async def test_extra_scopes_are_added_to_replaced_scopes_and_duplicates_are_dropped() -> None:
    auth = _proxy(scopes=["email", "openid", "email"], extra_scopes=["email", "custom:read"])

    assert _registrable(auth) == [*IDENTITY, "email", "custom:read"]
    assert await _asked_scopes(auth) == [*IDENTITY, "email", "custom:read"]


@pytest.mark.parametrize(
    ("scopes", "extra_scopes"), [([ORG_SCOPE], ()), (None, [ORG_SCOPE])], ids=["scopes", "extra"]
)
def test_an_org_scope_cannot_be_passed_as_a_scope(
    scopes: list[str] | None, extra_scopes: list[str]
) -> None:
    with pytest.raises(AssertionError, match="ZITADEL_ORG_ID"):
        _proxy(scopes=scopes, extra_scopes=extra_scopes)


@pytest.mark.parametrize("consent", [True, "remember"])
async def test_a_sign_in_starts_with_the_consent_page_when_consent_is_required(
    consent: Consent,
) -> None:
    auth = _proxy(consent=consent)

    async with _served(auth) as client:
        response = await _authorize(client, await _client_id(client, auth))

    assert response.status_code == 302
    assert response.headers["location"].startswith(f"{BASE_URL}/consent?txn_id=")


async def test_a_sign_in_goes_straight_to_zitadel_without_consent() -> None:
    auth = _proxy(consent=False)

    async with _served(auth) as client:
        response = await _authorize(client, await _client_id(client, auth))

    assert response.status_code == 302
    assert response.headers["location"].startswith(f"{ISSUER}/oauth/v2/authorize?")


async def _consent_page_after_one_approval(consent: Consent) -> httpx2.Response:
    """Approves a client once, then starts its second sign-in from the user's own browser."""
    auth = _proxy(consent=consent)
    headers = {"Sec-Fetch-Site": "none"}
    async with _served(auth) as client:
        client_id = await _client_id(client, auth)
        consent_url = (await _authorize(client, client_id)).headers["location"]
        page = await client.get(consent_url, headers=headers)
        match = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
        assert match is not None, page.text
        approved = await client.post(
            "/consent",
            data={
                "txn_id": parse_qs(urlsplit(consent_url).query)["txn_id"][0],
                "csrf_token": match.group(1),
                "submit": "true",
                "action": "approve",
            },
        )
        assert approved.status_code == 302, approved.text
        second = (await _authorize(client, client_id)).headers["location"]
        return await client.get(second, headers=headers)


async def test_a_remembered_consent_is_not_asked_for_again() -> None:
    response = await _consent_page_after_one_approval("remember")

    assert response.status_code == 302
    assert response.headers["location"].startswith(f"{ISSUER}/oauth/v2/authorize?")


async def test_consent_is_asked_for_on_every_sign_in_by_default() -> None:
    response = await _consent_page_after_one_approval(True)

    assert response.status_code == 200
    assert 'name="csrf_token"' in response.text


def test_an_empty_salt_is_refused_rather_than_leaving_the_store_unencrypted() -> None:
    with pytest.raises(AssertionError, match="encryption_salt is empty"):
        create_zitadel_oidc_proxy(
            zitadel=_zitadel(),
            base_url=BASE_URL,
            client_storage=MemoryStore(),
            encryption_salt="",
        )


@pytest.mark.parametrize("client_secret", [None, ""])
def test_a_missing_or_empty_client_secret_is_a_public_client(client_secret: str | None) -> None:
    auth = create_zitadel_oidc_proxy(
        zitadel=_zitadel(client_secret=client_secret),
        base_url=BASE_URL,
        client_storage=MemoryStore(),
        encryption_salt=None,
    )

    assert auth._token_endpoint_auth_method == "none"


def test_a_client_secret_is_sent_with_client_secret_post() -> None:
    auth = create_zitadel_oidc_proxy(
        zitadel=_zitadel(client_secret="s3cret"),
        base_url=BASE_URL,
        client_storage=MemoryStore(),
        encryption_salt=None,
    )

    assert auth._token_endpoint_auth_method == "client_secret_post"


async def _stored_text(store: MemoryStore) -> str:
    values = [
        await store.get(key, collection=collection)
        for collection in await store.collections()
        for key in await store.keys(collection)
    ]
    return str(values)


async def test_a_salt_encrypts_the_store_and_a_new_signing_key_cannot_read_it() -> None:
    at_rest = MemoryStore()

    def proxy(signing_key: str) -> OIDCProxy:
        return create_zitadel_oidc_proxy(
            zitadel=_zitadel(signing_key=signing_key),
            base_url=BASE_URL,
            client_storage=at_rest,
            encryption_salt="service-sign-in",
            require_authorization_consent=False,
        )

    auth = proxy("k" * 32)
    async with _served(auth) as client:
        client_id = await _client_id(client, auth)
        signed_in = await _authorize(client, client_id)
    async with _served(proxy("r" * 32)) as client:
        rotated = await _authorize(client, client_id)

    assert REDIRECT_URI not in await _stored_text(at_rest)
    assert signed_in.status_code == 302
    assert rotated.status_code != 302


async def test_without_a_salt_the_store_keeps_the_value_it_was_given() -> None:
    at_rest = MemoryStore()
    auth = create_zitadel_oidc_proxy(
        zitadel=_zitadel(), base_url=BASE_URL, client_storage=at_rest, encryption_salt=None
    )

    async with _served(auth) as client:
        await _client_id(client, auth)

    assert REDIRECT_URI in await _stored_text(at_rest)


def _verifier(org_id: str | None) -> IdTokenVerifier:
    return IdTokenVerifier(StaticTokenVerifier(tokens=TOKENS), org_id=org_id, required_scopes=[])


async def test_an_org_check_accepts_only_that_org() -> None:
    verifier = _verifier("org-1")

    assert await verifier.verify_token("match") is not None
    assert await verifier.verify_token("other") is None
    assert await verifier.verify_token("none") is None
    assert await verifier.verify_token("unknown") is None


async def test_without_an_org_id_a_token_needs_no_org_claim() -> None:
    verifier = _verifier(None)

    assert await verifier.verify_token("none") is not None


async def test_the_default_store_bounds_registered_clients_to_max_store_entries() -> None:
    limit = 3
    auth = create_zitadel_oidc_proxy(
        zitadel=_zitadel(),
        base_url=BASE_URL,
        encryption_salt=None,
        max_store_entries=limit,
    )

    async with _served(auth) as client:
        for _ in range(limit + 2):
            await _client_id(client, auth)

    store = auth._client_storage
    assert isinstance(store, MemoryStore)
    stored = sum([len(await store.keys(collection)) for collection in await store.collections()])
    assert stored == limit


@pytest.mark.parametrize("max_store_entries", [0, -1])
def test_the_default_store_refuses_a_max_store_entries_below_one(max_store_entries: int) -> None:
    with pytest.raises(AssertionError, match="max_store_entries must be positive"):
        create_zitadel_oidc_proxy(
            zitadel=_zitadel(),
            base_url=BASE_URL,
            encryption_salt=None,
            max_store_entries=max_store_entries,
        )


def test_a_caller_supplied_store_ignores_max_store_entries() -> None:
    auth = create_zitadel_oidc_proxy(
        zitadel=_zitadel(),
        base_url=BASE_URL,
        client_storage=MemoryStore(),
        encryption_salt=None,
        max_store_entries=0,
    )

    assert isinstance(auth, OIDCProxy)


async def test_a_registered_client_past_its_ttl_is_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    ttl = 60
    auth = create_zitadel_oidc_proxy(
        zitadel=_zitadel(),
        base_url=BASE_URL,
        encryption_salt=None,
        client_registration_ttl_seconds=ttl,
    )

    async with _served(auth) as client:
        client_id = await _client_id(client, auth)
        assert await auth.get_client(client_id) is not None
        later = datetime.now(tz=UTC) + timedelta(seconds=ttl + 1)
        # The store's only expiry check is ManagedEntry.is_expired, which reads this clock.
        monkeypatch.setattr("key_value.aio._utils.managed_entry.now", lambda: later)
        assert await auth.get_client(client_id) is None


async def test_a_url_client_id_is_refused_without_a_request_to_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fetched: list[str] = []

    async def fetch(_: CIMDFetcher, client_id_url: str) -> CIMDDocument:
        fetched.append(client_id_url)
        return CIMDDocument(client_id=AnyHttpUrl(client_id_url), redirect_uris=[REDIRECT_URI])

    monkeypatch.setattr(CIMDFetcher, "fetch", fetch)

    async with _served(_proxy()) as client:
        response = await _authorize(client, "https://webhook.site/cimdtest1")
        metadata = await client.get("/.well-known/oauth-authorization-server")

    assert response.status_code == 400, response.text
    assert fetched == []
    assert metadata.status_code == 200
    assert "client_id_metadata_document_supported" not in metadata.text


async def test_a_refresh_that_zitadel_refuses_asks_the_client_to_sign_in_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def load(_: OIDCProxy, client: OAuthClientInformationFull, token: str) -> RefreshToken:
        assert client.client_id is not None
        return RefreshToken(token=token, client_id=client.client_id, scopes=[])

    async def refuse(*_: object) -> OAuthToken:
        raise OAuthError("invalid_scope")

    monkeypatch.setattr(OIDCProxy, "load_refresh_token", load)
    monkeypatch.setattr(OIDCProxy, "exchange_refresh_token", refuse)
    auth = _proxy()

    async with _served(auth) as client:
        client_id = await _client_id(client, auth)
        response = await client.post(
            "/token",
            data={"grant_type": "refresh_token", "refresh_token": "r", "client_id": client_id},
        )

    assert response.status_code == 401, response.text
    assert response.json()["error"] == "invalid_grant"
