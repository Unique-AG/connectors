"""Who a call is made as: the user the sign-in token names, never the one the caller claims."""

import logging
from unittest.mock import AsyncMock
from unittest.mock import patch

from fastmcp import FastMCP
from fastmcp.client import Client
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken
import httpx
import pytest
from unique_mcp.meta.keys import MetaKeys
from unique_mcp.unique_injectors import UniqueUserInfo
import unique_sdk

from space_config_mcp.mcp.dependencies import get_caller
from tests.offline_server import build_server

_DEPENDENCIES = "space_config_mcp.mcp.dependencies"
_COMPANY_CLAIM = "urn:zitadel:iam:user:resourceowner:id"
_FORGED_META: dict[str, object] = {
    MetaKeys.USER_ID: "forged-user",
    MetaKeys.COMPANY_ID: "forged-company",
    MetaKeys.ASSISTANT_ID: "assistant_testspace",
}


def _token(claims: dict[str, object] | None = None) -> AccessToken:
    return AccessToken(
        token="opaque",
        client_id="client",
        scopes=[],
        claims=claims
        if claims is not None
        else {"sub": "user-token", _COMPANY_CLAIM: "company-token"},
    )


@pytest.fixture(autouse=True)
def dev_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """A dev identity is set, so a test fails if a signed-in request ever falls back to it."""
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "true")
    monkeypatch.setenv("UNIQUE_AUTH_USER_ID", "dev-user")
    monkeypatch.setenv("UNIQUE_AUTH_COMPANY_ID", "dev-company")
    monkeypatch.setenv("UNIQUE_AUTH_ASSISTANT_ID", "assistant_dev")
    monkeypatch.delenv("ZITADEL_BASE_URL", raising=False)


class TestSignedInRequest:
    async def test_is_the_user_the_token_names_not_the_one_in_the_metadata(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with (
            patch(f"{_DEPENDENCIES}.get_access_token", return_value=_token()),
            patch(f"{_DEPENDENCIES}.get_request_meta", return_value=_FORGED_META),
            caplog.at_level(logging.WARNING, logger=_DEPENDENCIES),
        ):
            caller = await get_caller()
        assert caller == ("user-token", "company-token")
        assert "different user or company" in caplog.text
        assert "forged" not in caplog.text

    async def test_does_not_warn_when_the_metadata_names_the_same_user(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        same: dict[str, object] = {
            MetaKeys.USER_ID: "user-token",
            MetaKeys.COMPANY_ID: "company-token",
        }
        with (
            patch(f"{_DEPENDENCIES}.get_access_token", return_value=_token()),
            patch(f"{_DEPENDENCIES}.get_request_meta", return_value=same),
            caplog.at_level(logging.WARNING, logger=_DEPENDENCIES),
        ):
            caller = await get_caller()
        assert caller == ("user-token", "company-token")
        assert caplog.text == ""

    async def test_needs_no_identity_in_the_metadata(self) -> None:
        with (
            patch(f"{_DEPENDENCIES}.get_access_token", return_value=_token()),
            patch(f"{_DEPENDENCIES}.get_request_meta", return_value=None),
        ):
            assert await get_caller() == ("user-token", "company-token")

    async def test_asks_the_identity_provider_when_the_token_carries_no_claims(self) -> None:
        info = UniqueUserInfo(user_id="user-info", company_id="company-info")
        with (
            patch(f"{_DEPENDENCIES}.get_access_token", return_value=_token({})),
            patch(f"{_DEPENDENCIES}.get_request_meta", return_value=_FORGED_META),
            patch(f"{_DEPENDENCIES}.get_unique_userinfo", new=AsyncMock(return_value=info)),
        ):
            assert await get_caller() == ("user-info", "company-info")

    @pytest.mark.parametrize(
        "userinfo",
        [
            AsyncMock(return_value=None),
            AsyncMock(side_effect=ValueError("userinfo incomplete")),
            AsyncMock(side_effect=httpx.ConnectError("unreachable")),
        ],
    )
    async def test_refuses_a_token_that_names_nobody_instead_of_using_the_dev_user(
        self, userinfo: AsyncMock
    ) -> None:
        with (
            patch(f"{_DEPENDENCIES}.get_access_token", return_value=_token({"sub": "only-user"})),
            patch(f"{_DEPENDENCIES}.get_request_meta", return_value=_FORGED_META),
            patch(f"{_DEPENDENCIES}.get_unique_userinfo", new=userinfo),
            pytest.raises(ToolError, match="Cannot tell who is calling"),
        ):
            await get_caller()


class TestRequestWithoutToken:
    async def test_uses_the_metadata_in_local_development(self) -> None:
        with patch(f"{_DEPENDENCIES}.get_request_meta", return_value=_FORGED_META):
            assert await get_caller() == ("forged-user", "forged-company")

    async def test_falls_back_to_the_dev_user_when_the_dev_flag_allows_it(self) -> None:
        with patch(f"{_DEPENDENCIES}.get_request_meta", return_value=None):
            assert await get_caller() == ("dev-user", "dev-company")

    async def test_refuses_without_the_dev_flag(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ALLOW_EPHEMERAL_OAUTH_STORAGE")
        with (
            patch(f"{_DEPENDENCIES}.get_request_meta", return_value=None),
            pytest.raises(ToolError, match="Cannot resolve caller identity"),
        ):
            await get_caller()

    async def test_refuses_when_sign_in_is_configured(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ZITADEL_BASE_URL", "https://id.example")
        with (
            patch(f"{_DEPENDENCIES}.get_request_meta", return_value=_FORGED_META),
            pytest.raises(ToolError, match="Sign-in is required"),
        ):
            await get_caller()


class TestThroughATool:
    """The whole path: every call to the API is made as the token's user."""

    @staticmethod
    def _space() -> unique_sdk.Space:
        space = unique_sdk.Space(user_id="u", company_id="c", id="assistant_testspace")
        space["name"] = "Test Space"
        space["modules"] = []
        return space

    async def test_makes_every_api_call_as_the_token_user(self) -> None:
        calls: list[tuple[str, str, str]] = []
        space = self._space()

        async def get_space(user_id: str, company_id: str, space_id: str) -> unique_sdk.Space:
            calls.append((user_id, company_id, space_id))
            return space

        server: FastMCP = build_server(auth_settings=None)
        with (
            patch(f"{_DEPENDENCIES}.get_access_token", return_value=_token()),
            patch("unique_sdk.Space.get_space_async", new=get_space),
        ):
            async with Client(server) as client:
                result = await client.call_tool("get_space", {}, meta=_FORGED_META)
        assert not result.is_error
        assert calls
        assert set(calls) == {("user-token", "company-token", "assistant_testspace")}

    async def test_refuses_a_space_the_token_user_cannot_read(self) -> None:
        async def get_space(*_: object) -> unique_sdk.Space:
            raise unique_sdk.InvalidRequestError("denied", None)

        server: FastMCP = build_server(auth_settings=None)
        with (
            patch(f"{_DEPENDENCIES}.get_access_token", return_value=_token()),
            patch("unique_sdk.Space.get_space_async", new=get_space),
        ):
            async with Client(server) as client:
                result = await client.call_tool(
                    "get_space", {}, meta=_FORGED_META, raise_on_error=False
                )
        assert result.is_error
