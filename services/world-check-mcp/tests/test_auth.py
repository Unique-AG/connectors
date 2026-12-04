from fastmcp.server.auth.oidc_proxy import OIDCProxy
import httpx2
from key_value.aio.stores.memory import MemoryStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
from mcp_auth.zitadel import IdTokenVerifier
from mcp_configs import ServerSettings
from mcp_configs import ZitadelSettings
from pydantic import AnyHttpUrl
from pydantic import SecretStr
import pytest

from world_check_mcp.mcp import create_auth
from world_check_mcp.mcp.auth import zitadel as zitadel_auth
from world_check_mcp.persistence import StoreSettings

ISSUER = "https://zitadel.example.com"
IDENTITY_SCOPES = ["openid", "profile", "urn:zitadel:iam:user:resourceowner"]
OIDC_CONFIGURATION = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/oauth/v2/authorize",
    "token_endpoint": f"{ISSUER}/oauth/v2/token",
    "jwks_uri": f"{ISSUER}/oauth/v2/keys",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
}
STORE = StoreSettings(
    url=SecretStr("postgresql://user:secret@localhost:5432/world_check"),
    _env_file=None,  # pyright: ignore[reportCallIssue]
)


@pytest.fixture
def zitadel_discovery(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The discovery URLs the proxy fetched, answered without a network."""
    requested: list[str] = []

    def get(url: str, **_: object) -> httpx2.Response:
        requested.append(url)
        return httpx2.Response(200, json=OIDC_CONFIGURATION, request=httpx2.Request("GET", url))

    monkeypatch.setattr(httpx2, "get", get)
    return requested


def test_create_auth_signs_no_one_in_without_zitadel_settings(
    server_settings: ServerSettings,
) -> None:
    assert create_auth(zitadel=None, server=server_settings, store=None) is None


def test_create_auth_signs_in_through_the_zitadel_it_is_given(
    server_settings: ServerSettings, zitadel_discovery: list[str]
) -> None:
    zitadel = ZitadelSettings(
        base_url=AnyHttpUrl(ISSUER),
        client_id="world-check",
        jwt_signing_key=SecretStr("k" * 32),
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )

    auth = create_auth(zitadel=zitadel, server=server_settings, store=STORE)

    assert isinstance(auth, OIDCProxy)
    assert zitadel_discovery == [f"{ISSUER}/.well-known/openid-configuration"]
    assert auth.required_scopes == IDENTITY_SCOPES


@pytest.mark.usefixtures("zitadel_discovery")
def test_create_auth_asks_for_the_organisation_scope_without_registering_it(
    server_settings: ServerSettings,
) -> None:
    zitadel = ZitadelSettings(
        base_url=AnyHttpUrl(ISSUER),
        client_id="world-check",
        jwt_signing_key=SecretStr("k" * 32),
        org_id="123456789",
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )

    auth = create_auth(zitadel=zitadel, server=server_settings, store=STORE)

    assert isinstance(auth, OIDCProxy)
    registration = auth.client_registration_options
    assert registration is not None
    assert registration.valid_scopes is not None
    assert "urn:zitadel:iam:org:id:123456789" not in registration.valid_scopes
    assert "urn:zitadel:iam:org:id:123456789" not in auth.required_scopes
    assert "urn:zitadel:iam:org:id:123456789" in auth._extra_authorize_params["scope"].split()
    assert isinstance(auth._token_validator, IdTokenVerifier)
    assert auth._token_validator._org_id == "123456789"


@pytest.mark.usefixtures("zitadel_discovery")
def test_create_auth_asks_zitadel_for_a_refresh_token_without_requiring_one(
    server_settings: ServerSettings,
) -> None:
    zitadel = ZitadelSettings(
        base_url=AnyHttpUrl(ISSUER),
        client_id="world-check",
        jwt_signing_key=SecretStr("k" * 32),
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )

    auth = create_auth(zitadel=zitadel, server=server_settings, store=STORE)

    assert isinstance(auth, OIDCProxy)
    registration = auth.client_registration_options
    assert registration is not None
    assert registration.valid_scopes is not None
    assert "offline_access" in auth._extra_authorize_params["scope"].split()
    assert "offline_access" in registration.valid_scopes
    assert "offline_access" not in auth.required_scopes


@pytest.mark.usefixtures("zitadel_discovery")
async def test_the_sign_in_state_stays_readable_under_the_salt_it_was_written_with(
    server_settings: ServerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    signing_key = "k" * 32
    at_rest = MemoryStore()

    def sign_in_store(_: StoreSettings) -> MemoryStore:
        return at_rest

    monkeypatch.setattr(zitadel_auth, "sign_in_store", sign_in_store)
    written_before = FernetEncryptionWrapper(
        key_value=at_rest,
        source_material=signing_key,
        salt="world-check-mcp-sign-in",
        raise_on_decryption_error=False,
    )
    await written_before.put("client-1", {"token": "plain-token"}, collection="clients")
    zitadel = ZitadelSettings(
        base_url=AnyHttpUrl(ISSUER),
        client_id="world-check",
        jwt_signing_key=SecretStr(signing_key),
        _env_file=None,  # pyright: ignore[reportCallIssue]
    )

    auth = create_auth(zitadel=zitadel, server=server_settings, store=STORE)

    assert isinstance(auth, OIDCProxy)
    assert "plain-token" not in str(await at_rest.get("client-1", collection="clients"))
    assert await auth._client_storage.get("client-1", collection="clients") == {
        "token": "plain-token"
    }
