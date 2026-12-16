"""The MCP server bindings `revert_space` and `import_space_config` write back."""

from collections.abc import Generator
from contextlib import contextmanager
import json
from typing import cast, final
from unittest.mock import AsyncMock
from unittest.mock import patch

from fastmcp import FastMCP
from fastmcp.client import Client
from fastmcp.exceptions import ToolError
import pytest
import unique_sdk

from space_config_mcp.persistence import Persistence
from tests.answers import approve
from tests.offline_server import build_server

_SPACE = "assistant_testspace"
type Servers = list[dict[str, object]]


def _server(
    server_id: str, *tools: str, restricted_to: list[str] | None = None
) -> dict[str, object]:
    return {
        "id": server_id,
        "name": server_id.upper(),
        "isSpaceRestricted": restricted_to is not None,
        "allowedSpaceIds": restricted_to or [],
        "tools": [{"name": name} for name in tools],
    }


_CATALOGUE: Servers = [
    _server("srv_docs", "search", "summarise"),
    _server("srv_mail", "send"),
    _server("srv_secret", "peek", restricted_to=["assistant_other"]),
]


@pytest.fixture(autouse=True)
def identity_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "true")
    monkeypatch.setenv("UNIQUE_AUTH_USER_ID", "user-test")
    monkeypatch.setenv("UNIQUE_AUTH_COMPANY_ID", "company-test")
    monkeypatch.setenv("UNIQUE_AUTH_ASSISTANT_ID", _SPACE)
    monkeypatch.delenv("ZITADEL_BASE_URL", raising=False)


@pytest.fixture
def server() -> FastMCP:
    return build_server(auth_settings=None)


@final
class Platform:
    """What the fake platform recorded."""

    def __init__(
        self, *, update_space: AsyncMock, snapshot: AsyncMock, catalogue: AsyncMock
    ) -> None:
        self.update_space: AsyncMock = update_space
        self.snapshot: AsyncMock = snapshot
        self.catalogue: AsyncMock = catalogue

    @property
    def written(self) -> dict[str, object]:
        call = self.update_space.await_args
        assert call is not None
        return cast(dict[str, object], call.kwargs)


@contextmanager
def _platform(snapshot: dict[str, object] | None = None) -> Generator[Platform]:
    update_space = AsyncMock(return_value=unique_sdk.Space(user_id="u", company_id="c", id=_SPACE))
    taken = AsyncMock(return_value={"snapshot_id": "cver_pre"})
    catalogue = AsyncMock(return_value={"mcpServers": _CATALOGUE})
    with (
        patch.object(Persistence, "get_snapshot", new=AsyncMock(return_value=snapshot)),
        patch("space_config_mcp.contexts.snapshots.manage.snapshot_space", new=taken),
        patch("unique_sdk.Space.update_space_async", new=update_space),
        patch("unique_sdk.MCP.list_servers_async", new=catalogue),
    ):
        yield Platform(update_space=update_space, snapshot=taken, catalogue=catalogue)


async def _revert(
    server: FastMCP, bindings: object, *, key: str = "assistantMcpServers"
) -> tuple[Platform, dict[str, object]]:
    snapshot: dict[str, object] = {"name": "Old", key: bindings}
    with _platform(snapshot) as platform:
        async with Client(server, elicitation_handler=approve) as client:
            result = await client.call_tool("revert_space", {"snapshot_id": "cver_1"})
    assert result.structured_content is not None
    return platform, result.structured_content


def _binding(server_id: str, **fields: object) -> dict[str, object]:
    return {
        "id": f"row_{server_id}",
        "name": server_id.upper(),
        "assistantId": _SPACE,
        "mcpServerId": server_id,
        "isEnabled": True,
        "createdAt": "2026-12-01T10:00:00Z",
        "updatedAt": "2026-12-02T10:00:00Z",
        **fields,
    }


class TestWhatIsWritten:
    async def test_a_switched_off_server_is_written_with_no_tools(self, server: FastMCP) -> None:
        platform, _ = await _revert(server, [_binding("srv_docs", isEnabled=False)])
        assert platform.written["mcpServers"] == [{"mcpServerId": "srv_docs", "tools": []}]

    async def test_only_the_tools_that_are_on_are_listed(self, server: FastMCP) -> None:
        tools = [
            {"name": "search", "isEnabled": True},
            {"name": "summarise", "isEnabled": False},
        ]
        platform, _ = await _revert(server, [_binding("srv_docs", tools=tools)])
        assert platform.written["mcpServers"] == [
            {"mcpServerId": "srv_docs", "tools": [{"name": "search", "isEnabled": True}]}
        ]

    async def test_a_server_with_every_tool_off_is_written_as_off(self, server: FastMCP) -> None:
        tools = [{"name": "search", "isEnabled": False}]
        platform, _ = await _revert(server, [_binding("srv_docs", tools=tools)])
        assert platform.written["mcpServers"] == [{"mcpServerId": "srv_docs", "tools": []}]

    async def test_a_server_that_made_no_tool_choice_gets_no_tools_key(
        self, server: FastMCP
    ) -> None:
        platform, _ = await _revert(server, [_binding("srv_mail"), _binding("srv_docs", tools=[])])
        assert platform.written["mcpServers"] == [
            {"mcpServerId": "srv_mail"},
            {"mcpServerId": "srv_docs"},
        ]

    async def test_a_hand_written_mcp_servers_key_is_read_too(self, server: FastMCP) -> None:
        platform, result = await _revert(server, [{"mcpServerId": "srv_mail"}], key="mcpServers")
        assert platform.written["mcpServers"] == [{"mcpServerId": "srv_mail"}]
        assert result["mcp_servers_skipped"] == []

    async def test_a_config_without_bindings_writes_none_and_asks_for_no_catalogue(
        self, server: FastMCP
    ) -> None:
        with _platform({"name": "Old"}) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                await client.call_tool("revert_space", {"snapshot_id": "cver_1"})
        assert "mcpServers" not in platform.written
        platform.catalogue.assert_not_awaited()


class TestWhatIsLeftOut:
    async def test_a_server_the_company_no_longer_has_is_skipped_and_named(
        self, server: FastMCP
    ) -> None:
        platform, result = await _revert(server, [_binding("srv_gone"), _binding("srv_mail")])
        assert platform.written["mcpServers"] == [{"mcpServerId": "srv_mail"}]
        assert result["mcp_servers_skipped"] == [
            "SRV_GONE: the server is not available to this company any more"
        ]

    async def test_a_server_restricted_to_other_spaces_is_skipped(self, server: FastMCP) -> None:
        platform, result = await _revert(server, [_binding("srv_secret")])
        assert "mcpServers" not in platform.written
        assert result["mcp_servers_skipped"] == [
            "SRV_SECRET: the server is not allowed for this space"
        ]

    async def test_a_tool_the_server_lost_is_left_out_and_named(self, server: FastMCP) -> None:
        tools = [
            {"name": "search", "isEnabled": True},
            {"name": "retired", "isEnabled": True},
        ]
        platform, result = await _revert(server, [_binding("srv_docs", tools=tools)])
        assert platform.written["mcpServers"] == [
            {"mcpServerId": "srv_docs", "tools": [{"name": "search", "isEnabled": True}]}
        ]
        assert result["mcp_servers_skipped"] == [
            "SRV_DOCS: the tool retired does not exist any more, left out"
        ]

    async def test_a_server_whose_every_tool_is_gone_is_skipped(self, server: FastMCP) -> None:
        tools = [{"name": "retired", "isEnabled": True}]
        platform, result = await _revert(server, [_binding("srv_docs", tools=tools)])
        assert "mcpServers" not in platform.written
        assert result["mcp_servers_skipped"] == [
            "SRV_DOCS: none of the tools it had on exist any more"
        ]

    async def test_a_server_listed_twice_is_written_once(self, server: FastMCP) -> None:
        platform, result = await _revert(
            server, [_binding("srv_mail"), _binding("srv_mail", isEnabled=False)]
        )
        assert platform.written["mcpServers"] == [{"mcpServerId": "srv_mail"}]
        assert result["mcp_servers_skipped"] == ["SRV_MAIL: listed twice, the first one is used"]


class TestAMalformedBindingChangesNothing:
    @pytest.mark.parametrize(
        ("bindings", "complaint"),
        [
            ("srv_docs", "must be a list"),
            (["srv_docs"], "must be an object"),
            ([{"isEnabled": True}], "needs an mcpServerId"),
            ([{"mcpServerId": "srv_docs", "isEnabled": "false"}], "must be true or false"),
            ([{"mcpServerId": "srv_docs", "tools": "all"}], "must be a list"),
            (
                [{"mcpServerId": "srv_docs", "tools": [{"name": "search"}]}],
                "isEnabled true or false",
            ),
        ],
    )
    async def test_it_is_refused_before_a_snapshot_or_a_write(
        self, server: FastMCP, bindings: object, complaint: str
    ) -> None:
        snapshot: dict[str, object] = {"name": "Old", "assistantMcpServers": bindings}
        with _platform(snapshot) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                with pytest.raises(ToolError, match=complaint):
                    await client.call_tool("revert_space", {"snapshot_id": "cver_1"})
        platform.snapshot.assert_not_awaited()
        platform.update_space.assert_not_awaited()


class TestImport:
    async def test_an_export_comes_back_with_its_bindings(self, server: FastMCP) -> None:
        live = unique_sdk.Space(user_id="u", company_id="c", id=_SPACE)
        live["name"] = "Exported"
        live["assistantMcpServers"] = [
            _binding("srv_docs", tools=[{"name": "search", "isEnabled": True}]),
            _binding("srv_mail", isEnabled=False),
        ]
        with patch("unique_sdk.Space.get_space_async", new=AsyncMock(return_value=live)):
            async with Client(server, elicitation_handler=approve) as client:
                exported = await client.call_tool("export_space_config", {})
        assert exported.structured_content is not None
        config_json = cast(str, exported.structured_content["result"])
        assert json.loads(config_json)["assistantMcpServers"][0]["mcpServerId"] == "srv_docs"

        with _platform() as platform:
            async with Client(server, elicitation_handler=approve) as client:
                done = await client.call_tool("import_space_config", {"config_json": config_json})
        assert platform.written["mcpServers"] == [
            {"mcpServerId": "srv_docs", "tools": [{"name": "search", "isEnabled": True}]},
            {"mcpServerId": "srv_mail", "tools": []},
        ]
        assert done.structured_content is not None
        assert done.structured_content["mcp_servers_skipped"] == []

    async def test_a_malformed_binding_is_refused_before_a_snapshot_or_a_write(
        self, server: FastMCP
    ) -> None:
        config_json = json.dumps({"name": "X", "mcpServers": [{"isEnabled": True}]})
        with _platform() as platform:
            async with Client(server, elicitation_handler=approve) as client:
                with pytest.raises(ToolError, match="needs an mcpServerId"):
                    await client.call_tool("import_space_config", {"config_json": config_json})
        platform.snapshot.assert_not_awaited()
        platform.update_space.assert_not_awaited()
