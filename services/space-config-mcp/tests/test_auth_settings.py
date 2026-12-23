from pydantic import AnyHttpUrl
from pydantic import ValidationError
import pytest

from space_config_mcp.mcp import AuthSettings

_SETTINGS: dict[str, object] = {
    "UNIQUE_MCP_PUBLIC_BASE_URL": "http://localhost:8000",
    "ZITADEL_BASE_URL": "https://id.qa.unique.app",
    "ZITADEL_CLIENT_ID": "client",
    "ZITADEL_JWT_SIGNING_KEY": "k" * 32,
    "postgres_settings": None,
    "encryption_key": None,
    "allow_ephemeral_oauth_storage": True,
}


def _settings(**overrides: object) -> AuthSettings:
    return AuthSettings.model_validate({**_SETTINGS, **overrides})


def test_zitadel_over_https_is_accepted() -> None:
    assert _settings().zitadel_base_url == AnyHttpUrl("https://id.qa.unique.app")


def test_zitadel_over_http_on_localhost_is_accepted() -> None:
    assert _settings(ZITADEL_BASE_URL="http://localhost:8080").zitadel_base_url.host == "localhost"


def test_zitadel_over_http_elsewhere_is_refused_naming_the_variable() -> None:
    with pytest.raises(ValidationError, match="ZITADEL_BASE_URL must use https outside localhost"):
        _settings(ZITADEL_BASE_URL="http://id.qa.unique.app")


def test_a_short_signing_key_is_refused_naming_the_variable() -> None:
    with pytest.raises(ValidationError, match="ZITADEL_JWT_SIGNING_KEY"):
        _settings(ZITADEL_JWT_SIGNING_KEY="k" * 31)
