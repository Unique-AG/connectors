from pydantic import ValidationError
import pytest

from space_config_mcp import main
from space_config_mcp.mcp import AuthSettings

_SIGNING_KEY = "signing-key-that-must-never-be-logged-0123"
_SIGN_IN = {
    "UNIQUE_MCP_PUBLIC_BASE_URL": "http://localhost:8000",
    "ZITADEL_BASE_URL": "https://id.qa.unique.app",
    "ZITADEL_CLIENT_ID": "client",
    "ZITADEL_JWT_SIGNING_KEY": _SIGNING_KEY,
    "ALLOW_EPHEMERAL_OAUTH_STORAGE": "true",
}


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """No sign-in variable from the developer's shell or a `.env` file."""
    monkeypatch.setattr(
        AuthSettings, "model_config", {**AuthSettings.model_config, "env_file": None}
    )
    for variable in [*_SIGN_IN, "DATABASE_URL", "ENCRYPTION_KEY"]:
        monkeypatch.delenv(variable, raising=False)
    return monkeypatch


@pytest.mark.usefixtures("environment")
def test_without_any_sign_in_variable_the_server_starts_without_auth() -> None:
    assert main._auth_settings() is None


def test_every_sign_in_variable_set_signs_users_in(environment: pytest.MonkeyPatch) -> None:
    for variable, value in _SIGN_IN.items():
        environment.setenv(variable, value)

    settings = main._auth_settings()

    assert settings is not None
    assert settings.zitadel_client_id == "client"


def test_some_sign_in_variables_missing_stops_the_server(environment: pytest.MonkeyPatch) -> None:
    environment.setenv("ZITADEL_BASE_URL", "https://id.qa.unique.app")

    with pytest.raises(ValidationError, match="ZITADEL_CLIENT_ID"):
        main._auth_settings()


@pytest.mark.parametrize(
    ("variable", "value"),
    [("ZITADEL_BASE_URL", "http://id.qa.unique.app"), ("ZITADEL_JWT_SIGNING_KEY", "too-short")],
)
def test_an_invalid_sign_in_variable_stops_the_server_naming_it_without_its_value(
    environment: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    for name, default in _SIGN_IN.items():
        environment.setenv(name, default)
    environment.setenv(variable, value)

    with pytest.raises(ValidationError, match=variable) as raised:
        main._auth_settings()

    assert value not in str(raised.value)
    assert _SIGNING_KEY not in str(raised.value)
