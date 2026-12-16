"""The side panel tools, end to end through a FastMCP client with `unique_sdk` patched."""

from collections.abc import Generator
from contextlib import contextmanager
import json
from typing import cast
from unittest.mock import AsyncMock
from unittest.mock import patch

from fastmcp import FastMCP
from fastmcp.client import Client
from fastmcp.client.client import CallToolResult
from fastmcp.exceptions import ToolError
from mcp_elicitation import SKIP_CONFIRMATION_KEY
import mcp_types
from pydantic import BaseModel
from pydantic import Field
import pytest
import unique_sdk

from space_config_mcp import contexts
from space_config_mcp.upstream import Upstream
from tests.answers import AGREE
from tests.answers import answering
from tests.answers import approve
from tests.answers import ERAS
from tests.answers import KEEP
from tests.offline_server import build_server

_SNAPSHOT = "space_config_mcp.contexts.side_panel.set_side_panel.snapshot_space"
_CONTENT_ID = "cont_dashboard1"
_MEBIBYTE = 1024 * 1024


@pytest.fixture
def server() -> FastMCP:
    return build_server(auth_settings=None)


@pytest.fixture(autouse=True)
def identity_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "true")
    monkeypatch.setenv("UNIQUE_AUTH_USER_ID", "user-test")
    monkeypatch.setenv("UNIQUE_AUTH_COMPANY_ID", "company-test")
    monkeypatch.setenv("UNIQUE_AUTH_ASSISTANT_ID", "assistant_testspace")
    monkeypatch.delenv("ZITADEL_BASE_URL", raising=False)


class Platform(BaseModel):
    """What the fake platform saw, in the order it saw it."""

    events: list[str] = Field(default_factory=list)
    snapshot_labels: list[str] = Field(default_factory=list)
    written_settings: list[dict[str, object]] = Field(default_factory=list)


def _space(settings: dict[str, object] | None) -> unique_sdk.Space:
    space = unique_sdk.Space(
        user_id="user-test", company_id="company-test", id="assistant_testspace"
    )
    space["name"] = "Test Space"
    space["modules"] = []
    if settings is not None:
        space["settings"] = settings
    return space


def _content_info(
    *,
    mime_type: str = "text/html",
    byte_size: int = 2048,
    title: str | None = "dashboard.html",
) -> dict[str, object]:
    return {
        "contentInfo": [
            {
                "id": _CONTENT_ID,
                "key": "dashboard.html",
                "title": title,
                "mimeType": mime_type,
                "byteSize": byte_size,
            }
        ],
        "totalCount": 1,
    }


def _version(number: int) -> dict[str, object]:
    return {
        "id": f"cver_{number}",
        "versionNumber": number,
        "archivedAt": f"2026-11-0{number}T10:00:00Z",
        "byteSize": 1000 + number,
    }


@contextmanager
def _platform(
    *,
    settings: dict[str, object] | None,
    content: dict[str, object] | None = None,
    versions: list[dict[str, object]] | None = None,
) -> Generator[Platform]:
    """A platform that keeps the space's settings between a write and the next read."""
    space = _space(settings)
    platform = Platform()

    async def snapshot(**snapshot_arguments: object) -> None:
        platform.events.append("snapshot")
        platform.snapshot_labels.append(str(snapshot_arguments["label"]))

    async def update_space(*_: object, **patch: object) -> unique_sdk.Space:
        platform.events.append("update")
        written = cast(dict[str, object], patch["settings"])
        platform.written_settings.append(written)
        space["settings"] = written
        return space

    with (
        patch(_SNAPSHOT, new=snapshot),
        patch("unique_sdk.Space.get_space_async", new=AsyncMock(return_value=space)),
        patch("unique_sdk.Space.update_space_async", new=update_space),
        patch(
            "unique_sdk.Content.get_info_async",
            new=AsyncMock(
                return_value=content
                if content is not None
                else {"contentInfo": [], "totalCount": 0}
            ),
        ),
        patch(
            "unique_sdk.Content.versions_async",
            new=AsyncMock(return_value={"data": versions or [], "object": "list"}),
        ),
    ):
        yield platform


def _data(result: CallToolResult) -> dict[str, object]:
    assert not result.is_error
    if result.structured_content is not None:
        return cast(dict[str, object], result.structured_content)
    content = result.content[0]
    assert isinstance(content, mcp_types.TextContent)
    return cast(dict[str, object], json.loads(content.text))


def _error_text(result: CallToolResult) -> str:
    assert result.is_error
    content = result.content[0]
    assert isinstance(content, mcp_types.TextContent)
    return content.text


class TestGetSidePanel:
    async def test_reports_an_unset_panel_as_disabled_without_a_file(self, server: FastMCP) -> None:
        with _platform(settings={"chatBanner": {"title": "x"}}):
            async with Client(server, elicitation_handler=approve) as client:
                data = _data(await client.call_tool("get_side_panel", {}))
        assert data["enabled"] is False
        assert data["content_id"] is None
        assert data["file"] is None
        assert data["warnings"] == []

    async def test_describes_the_file_with_its_versions_newest_first(self, server: FastMCP) -> None:
        settings: dict[str, object] = {
            "sidePanel": {"enabled": True, "contentId": _CONTENT_ID, "fullscreen": False}
        }
        with _platform(
            settings=settings,
            content=_content_info(),
            versions=[_version(1), _version(3), _version(2)],
        ):
            async with Client(server, elicitation_handler=approve) as client:
                data = _data(await client.call_tool("get_side_panel", {}))
        file = cast(dict[str, object], data["file"])
        versions = cast(list[dict[str, object]], file["archived_versions"])
        assert data["enabled"] is True
        assert data["fullscreen"] is False
        assert file["name"] == "dashboard.html"
        assert file["size_bytes"] == 2048
        assert [version["version_number"] for version in versions] == [3, 2, 1]
        assert versions[0]["version_id"] == "cver_3"
        assert data["warnings"] == []

    async def test_warns_when_the_file_is_missing(self, server: FastMCP) -> None:
        settings: dict[str, object] = {"sidePanel": {"enabled": True, "contentId": _CONTENT_ID}}
        with _platform(settings=settings, content=None):
            async with Client(server, elicitation_handler=approve) as client:
                data = _data(await client.call_tool("get_side_panel", {}))
        assert data["file"] is None
        assert any("not found" in warning for warning in cast(list[str], data["warnings"]))

    async def test_warns_that_a_file_path_wins_over_the_content_id(self, server: FastMCP) -> None:
        settings: dict[str, object] = {
            "sidePanel": {
                "enabled": True,
                "contentId": _CONTENT_ID,
                "filePath": "$UNIQUE_HOME/a.html",
            }
        }
        with _platform(settings=settings, content=_content_info()):
            async with Client(server, elicitation_handler=approve) as client:
                data = _data(await client.call_tool("get_side_panel", {}))
        assert data["file_path"] == "$UNIQUE_HOME/a.html"
        assert any("filePath" in warning for warning in cast(list[str], data["warnings"]))

    async def test_warns_when_a_named_file_is_not_enabled(self, server: FastMCP) -> None:
        settings: dict[str, object] = {"sidePanel": {"enabled": False, "contentId": _CONTENT_ID}}
        with _platform(settings=settings, content=_content_info()):
            async with Client(server, elicitation_handler=approve) as client:
                data = _data(await client.call_tool("get_side_panel", {}))
        assert any("enabled" in warning for warning in cast(list[str], data["warnings"]))


class TestSetSidePanel:
    async def test_changes_only_the_side_panel_block_of_the_settings(self, server: FastMCP) -> None:
        settings: dict[str, object] = {
            "chatBanner": {"title": "Keep me"},
            "sidePanel": {"enabled": False, "fullscreen": True, "showHeader": False},
        }
        with _platform(settings=settings, content=_content_info()) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                data = _data(await client.call_tool("set_side_panel", {"content_id": _CONTENT_ID}))
        assert platform.written_settings == [
            {
                "chatBanner": {"title": "Keep me"},
                "sidePanel": {
                    "enabled": True,
                    "contentId": _CONTENT_ID,
                    "fullscreen": True,
                    "showHeader": False,
                },
            }
        ]
        assert data["content_id"] == _CONTENT_ID
        assert data["enabled"] is True

    async def test_takes_a_snapshot_before_writing(self, server: FastMCP) -> None:
        with _platform(settings={}, content=_content_info()) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                await client.call_tool("set_side_panel", {"content_id": _CONTENT_ID})
        assert platform.events == ["snapshot", "update"]
        assert platform.snapshot_labels == ["pre-set_side_panel"]

    async def test_sets_the_fullscreen_choice_when_given(self, server: FastMCP) -> None:
        with _platform(settings={}, content=_content_info()) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                await client.call_tool(
                    "set_side_panel", {"content_id": _CONTENT_ID, "fullscreen": True}
                )
        written = platform.written_settings[-1]
        assert cast(dict[str, object], written["sidePanel"])["fullscreen"] is True

    async def test_refuses_a_file_that_is_not_html(self, server: FastMCP) -> None:
        with _platform(settings={}, content=_content_info(mime_type="application/pdf")) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                result = await client.call_tool(
                    "set_side_panel", {"content_id": _CONTENT_ID}, raise_on_error=False
                )
        assert "not HTML" in _error_text(result)
        assert platform.events == []

    async def test_accepts_an_html_type_with_a_charset(self, server: FastMCP) -> None:
        with _platform(
            settings={}, content=_content_info(mime_type="text/html; charset=utf-8")
        ) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                result = await client.call_tool("set_side_panel", {"content_id": _CONTENT_ID})
        assert not result.is_error
        assert len(platform.written_settings) == 1

    async def test_refuses_a_file_over_the_seven_mebibyte_cap(self, server: FastMCP) -> None:
        with _platform(settings={}, content=_content_info(byte_size=7 * _MEBIBYTE + 1)) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                result = await client.call_tool(
                    "set_side_panel", {"content_id": _CONTENT_ID}, raise_on_error=False
                )
        assert "7 MiB" in _error_text(result)
        assert platform.events == []

    async def test_refuses_a_file_it_cannot_find(self, server: FastMCP) -> None:
        with _platform(settings={}, content=None) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                result = await client.call_tool(
                    "set_side_panel", {"content_id": _CONTENT_ID}, raise_on_error=False
                )
        assert "not found" in _error_text(result)
        assert platform.events == []

    @pytest.mark.parametrize("content_id", ["dashboard.html", "scope_abc123", "cont_", "cont_a/b"])
    async def test_refuses_an_id_that_is_not_a_content_id(
        self, server: FastMCP, content_id: str
    ) -> None:
        with _platform(settings={}, content=_content_info()) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                result = await client.call_tool(
                    "set_side_panel", {"content_id": content_id}, raise_on_error=False
                )
        assert result.is_error
        assert platform.events == []

    async def test_refuses_while_a_file_path_would_win_unless_it_is_cleared(
        self, server: FastMCP
    ) -> None:
        settings: dict[str, object] = {
            "sidePanel": {"enabled": True, "filePath": "$UNIQUE_HOME/remy/dashboard.html"}
        }
        with _platform(settings=settings, content=_content_info()) as platform:
            async with Client(server, elicitation_handler=approve) as client:
                refused = await client.call_tool(
                    "set_side_panel", {"content_id": _CONTENT_ID}, raise_on_error=False
                )
                assert "clear_file_path" in _error_text(refused)
                assert platform.events == []
                await client.call_tool(
                    "set_side_panel", {"content_id": _CONTENT_ID, "clear_file_path": True}
                )
        assert platform.written_settings[-1]["sidePanel"] == {
            "enabled": True,
            "contentId": _CONTENT_ID,
        }


_CURRENT_PANEL: dict[str, object] = {"sidePanel": {"enabled": True, "contentId": "cont_current"}}


class TestPlanSidePanelSwitch:
    async def _plan(self, *, clear_file_path: bool = False) -> contexts.SidePanelSwitch:
        return await contexts.plan_side_panel_switch(
            upstream=Upstream(),
            user_id="user-test",
            company_id="company-test",
            space_id="assistant_testspace",
            content_id=_CONTENT_ID,
            clear_file_path=clear_file_path,
        )

    async def test_names_the_file_it_would_show_and_the_one_it_would_replace(self) -> None:
        with _platform(settings=_CURRENT_PANEL, content=_content_info()):
            switch = await self._plan()
        assert switch.new_file_name == "dashboard.html"
        assert switch.current_file_name == "dashboard.html"
        assert switch.changes_panel is True

    async def test_names_no_current_file_for_a_panel_that_shows_none(self) -> None:
        with _platform(settings={}, content=_content_info()):
            switch = await self._plan()
        assert switch.current_file_name is None
        assert switch.changes_panel is True

    async def test_reports_no_change_when_the_file_is_already_shown(self) -> None:
        shown: dict[str, object] = {"sidePanel": {"enabled": True, "contentId": _CONTENT_ID}}
        with _platform(settings=shown, content=_content_info()):
            switch = await self._plan()
        assert switch.changes_panel is False

    async def test_reports_a_change_when_the_file_is_shown_but_disabled(self) -> None:
        shown: dict[str, object] = {"sidePanel": {"enabled": False, "contentId": _CONTENT_ID}}
        with _platform(settings=shown, content=_content_info()):
            switch = await self._plan()
        assert switch.changes_panel is True

    async def test_reports_a_change_when_clearing_a_file_path_that_wins(self) -> None:
        shown: dict[str, object] = {
            "sidePanel": {"enabled": True, "contentId": _CONTENT_ID, "filePath": "$HOME/a.html"}
        }
        with _platform(settings=shown, content=_content_info()):
            switch = await self._plan(clear_file_path=True)
        assert switch.changes_panel is True


@pytest.mark.parametrize("era", ERAS)
class TestAskingBeforeTheSwitch:
    async def test_asks_and_switches_when_the_person_agrees(
        self, server: FastMCP, era: str
    ) -> None:
        handler, shown = answering(AGREE)
        with _platform(settings=_CURRENT_PANEL, content=_content_info()) as platform:
            async with Client(server, mode=era, elicitation_handler=handler) as client:
                data = _data(await client.call_tool("set_side_panel", {"content_id": _CONTENT_ID}))
        assert len(shown) == 1
        assert "'dashboard.html'" in shown[0].message
        assert "every user of the space" in shown[0].message.lower()
        assert data["content_id"] == _CONTENT_ID
        assert platform.events == ["snapshot", "update"]

    async def test_leaves_the_panel_alone_when_the_person_keeps_it_as_it_is(
        self, server: FastMCP, era: str
    ) -> None:
        handler, shown = answering(KEEP)
        with _platform(settings=_CURRENT_PANEL, content=_content_info()) as platform:
            async with Client(server, mode=era, elicitation_handler=handler) as client:
                with pytest.raises(ToolError, match="not a failure"):
                    await client.call_tool("set_side_panel", {"content_id": _CONTENT_ID})
        assert len(shown) == 1
        assert platform.events == []

    async def test_leaves_the_panel_alone_when_the_client_cannot_ask(
        self, server: FastMCP, era: str
    ) -> None:
        with _platform(settings=_CURRENT_PANEL, content=_content_info()) as platform:
            async with Client(server, mode=era) as client:
                with pytest.raises(ToolError, match="cannot ask"):
                    await client.call_tool("set_side_panel", {"content_id": _CONTENT_ID})
        assert platform.events == []

    async def test_switches_without_a_question_when_the_hub_says_nobody_has_to_confirm(
        self, server: FastMCP, era: str
    ) -> None:
        handler, shown = answering(KEEP)
        with _platform(settings=_CURRENT_PANEL, content=_content_info()) as platform:
            async with Client(server, mode=era, elicitation_handler=handler) as client:
                result = await client.call_tool(
                    "set_side_panel",
                    {"content_id": _CONTENT_ID},
                    meta={SKIP_CONFIRMATION_KEY: True},
                )
        assert not result.is_error
        assert shown == []
        assert platform.events == ["snapshot", "update"]

    async def test_neither_asks_nor_writes_when_the_panel_already_shows_the_file(
        self, server: FastMCP, era: str
    ) -> None:
        already: dict[str, object] = {"sidePanel": {"enabled": True, "contentId": _CONTENT_ID}}
        handler, shown = answering(KEEP)
        with _platform(settings=already, content=_content_info()) as platform:
            async with Client(server, mode=era, elicitation_handler=handler) as client:
                data = _data(await client.call_tool("set_side_panel", {"content_id": _CONTENT_ID}))
        assert shown == []
        assert platform.events == []
        assert data["content_id"] == _CONTENT_ID

    async def test_refuses_a_switch_it_cannot_make_before_asking_anyone(
        self, server: FastMCP, era: str
    ) -> None:
        handler, shown = answering(AGREE)
        with _platform(settings=_CURRENT_PANEL, content=_content_info(mime_type="image/png")):
            async with Client(server, mode=era, elicitation_handler=handler) as client:
                with pytest.raises(ToolError, match="not HTML"):
                    await client.call_tool("set_side_panel", {"content_id": _CONTENT_ID})
        assert shown == []
