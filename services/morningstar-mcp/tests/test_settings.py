from pydantic import ValidationError
import pytest

from morningstar_mcp.mcp import AuthSettings


@pytest.mark.parametrize(
    "host",
    ["https://chat.example.com", "chat.example.com:443", "*.example.com", "chat.example.com/cb"],
    ids=["a scheme", "a port", "a wildcard", "a path"],
)
def test_a_callback_host_that_could_never_match_stops_the_server_starting(host: str) -> None:
    with pytest.raises(ValidationError, match="is not a host name"):
        AuthSettings(extra_redirect_hosts=(host,))


def test_callback_hosts_and_schemes_given_alone_are_taken() -> None:
    settings = AuthSettings(
        allowed_redirect_hosts=("chat.example.com",),
        extra_redirect_hosts=("Hub.Example.COM.",),
        allowed_redirect_schemes=("cursor",),
    )

    assert settings.allowed_redirect_hosts == ("chat.example.com", "Hub.Example.COM.")


def test_a_scheme_given_with_its_separator_stops_the_server_starting() -> None:
    with pytest.raises(ValidationError, match="is not a scheme name"):
        AuthSettings(allowed_redirect_schemes=("cursor://",))
