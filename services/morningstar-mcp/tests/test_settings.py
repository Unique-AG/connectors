from pydantic import ValidationError
import pytest

from morningstar_mcp.mcp import AuthSettings
from morningstar_mcp.upstream import UpstreamSettings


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


@pytest.mark.parametrize("field", ["api_url", "mcp_url"])
def test_an_upstream_url_over_plain_http_stops_the_server_starting(field: str) -> None:
    with pytest.raises(ValidationError, match="must be https") as raised:
        UpstreamSettings.model_validate({field: "http://user:secret@morningstar.example.com/mcp"})

    assert "secret" not in str(raised.value)


@pytest.mark.parametrize("url", ["http://localhost:9000/mcp", "http://127.0.0.1:9000/mcp"])
def test_an_upstream_url_on_loopback_may_be_plain_http(url: str) -> None:
    assert str(UpstreamSettings.model_validate({"mcp_url": url}).mcp_url) == url
