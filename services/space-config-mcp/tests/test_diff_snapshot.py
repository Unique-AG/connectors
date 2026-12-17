"""`diff_snapshot`, through a real client with the platform faked."""

from collections.abc import Generator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock
from unittest.mock import patch

from fastmcp import FastMCP
from fastmcp.client import Client
from fastmcp.exceptions import ToolError
import pytest
import unique_sdk

from space_config_mcp.persistence import Persistence
from space_config_mcp.shared import SpaceConfigError
from tests.answers import approve
from tests.offline_server import build_server

_SPACE = "assistant_testspace"
type Change = dict[str, object]
_WRITTEN_AS = {"assistantMcpServers": "mcpServers"}
_CATALOGUE = {
    "mcpServers": [
        {
            "id": "srv_old",
            "name": "Old",
            "isSpaceRestricted": False,
            "allowedSpaceIds": [],
            "tools": [{"name": "search"}],
        }
    ]
}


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


def _space(fields: dict[str, object]) -> unique_sdk.Space:
    space = unique_sdk.Space(user_id="u", company_id="c", id=_SPACE)
    for key, value in fields.items():
        space[key] = value
    return space


def _module(name: str, configuration: dict[str, object], module_id: str = "mod_1") -> object:
    return {"id": module_id, "name": name, "weight": 1, "configuration": configuration}


async def _diff(
    server: FastMCP, *, snapshot: dict[str, object], live: dict[str, object]
) -> dict[str, object]:
    with (
        patch(
            "unique_sdk.Space.get_space_async", new=AsyncMock(return_value=_space(live))
        ) as get_space,
        patch.object(Persistence, "get_snapshot", new=AsyncMock(return_value=snapshot)),
    ):
        async with Client(server, elicitation_handler=approve) as client:
            result = await client.call_tool("diff_snapshot", {"snapshot_id": "cver_1"})
    get_space.assert_awaited_once()
    return cast(dict[str, object], result.structured_content)


def _changes(diff: dict[str, object]) -> dict[str, Change]:
    return {str(change["path"]): change for change in cast(list[Change], diff["changes"])}


class TestWhatCountsAsADifference:
    async def test_the_same_space_is_identical(self, server: FastMCP) -> None:
        config: dict[str, object] = {"name": "Sales", "settings": {"sidePanel": {"enabled": True}}}
        diff = await _diff(server, snapshot=config, live=config)
        assert diff == {
            "snapshot_id": "cver_1",
            "identical": True,
            "total_changes": 0,
            "truncated": False,
            "changes": [],
        }

    async def test_ids_and_timestamps_are_not_differences(self, server: FastMCP) -> None:
        snapshot: dict[str, object] = {
            "name": "Sales",
            "updatedAt": "2026-12-01T10:00:00Z",
            "assistantPrompts": [{"id": "prompt_old", "title": "Summarize", "prompt": "Short."}],
            "modules": [_module("TranslatorV2", {"a": 1}, "mod_old")],
        }
        live: dict[str, object] = {
            "name": "Sales",
            "updatedAt": "2026-12-16T09:00:00Z",
            "assistantPrompts": [{"id": "prompt_new", "title": "Summarize", "prompt": "Short."}],
            "modules": [_module("TranslatorV2", {"a": 1}, "mod_new")],
        }
        assert (await _diff(server, snapshot=snapshot, live=live))["identical"] is True

    async def test_an_unset_field_equals_a_missing_one(self, server: FastMCP) -> None:
        diff = await _diff(
            server, snapshot={"name": "Sales", "alert": None}, live={"name": "Sales"}
        )
        assert diff["identical"] is True

    async def test_a_reordered_list_of_named_rows_is_identical(self, server: FastMCP) -> None:
        first = {"title": "Summarize", "prompt": "Short."}
        second = {"title": "Translate", "prompt": "Into French."}
        diff = await _diff(
            server,
            snapshot={"assistantPrompts": [first, second]},
            live={"assistantPrompts": [second, first]},
        )
        assert diff["identical"] is True

    async def test_a_key_called_id_inside_a_configuration_is_compared(
        self, server: FastMCP
    ) -> None:
        diff = await _diff(
            server,
            snapshot={"modules": [_module("TranslatorV2", {"source": {"id": "a"}})]},
            live={"modules": [_module("TranslatorV2", {"source": {"id": "b"}})]},
        )
        assert set(_changes(diff)) == {"modules[TranslatorV2].configuration.source.id"}


class TestWhatItReports:
    async def test_a_changed_field_shows_both_values(self, server: FastMCP) -> None:
        diff = await _diff(server, snapshot={"name": "Sales"}, live={"name": "Sales (copy)"})
        assert diff["identical"] is False
        assert _changes(diff) == {
            "name": {
                "path": "name",
                "kind": "changed",
                "snapshot_value": '"Sales"',
                "current_value": '"Sales (copy)"',
                "restored_by_revert": True,
            }
        }

    async def test_a_nested_setting_is_named_by_its_path(self, server: FastMCP) -> None:
        diff = await _diff(
            server,
            snapshot={"settings": {"sidePanel": {"enabled": True, "contentId": "cont_old"}}},
            live={"settings": {"sidePanel": {"enabled": True, "contentId": "cont_new"}}},
        )
        change = _changes(diff)["settings.sidePanel.contentId"]
        assert change["snapshot_value"] == '"cont_old"'
        assert change["current_value"] == '"cont_new"'

    async def test_a_field_the_space_lost_or_gained_has_one_value(self, server: FastMCP) -> None:
        diff = await _diff(
            server,
            snapshot={"explanation": "Helps sales."},
            live={"alert": "Maintenance on Friday."},
        )
        assert _changes(diff) == {
            "explanation": {
                "path": "explanation",
                "kind": "only_in_snapshot",
                "snapshot_value": '"Helps sales."',
                "current_value": None,
                "restored_by_revert": True,
            },
            "alert": {
                "path": "alert",
                "kind": "only_in_current",
                "snapshot_value": None,
                "current_value": '"Maintenance on Friday."',
                "restored_by_revert": True,
            },
        }

    async def test_a_module_is_named_by_its_name(self, server: FastMCP) -> None:
        diff = await _diff(
            server,
            snapshot={"modules": [_module("SwappableIntelligence", {"maxTurns": 10})]},
            live={"modules": [_module("SwappableIntelligence", {"maxTurns": 50})]},
        )
        change = _changes(diff)["modules[SwappableIntelligence].configuration.maxTurns"]
        assert (change["snapshot_value"], change["current_value"]) == ("10", "50")

    async def test_a_module_added_since_is_one_difference(self, server: FastMCP) -> None:
        diff = await _diff(
            server,
            snapshot={"modules": []},
            live={"modules": [_module("TranslatorV2", {"a": 1})]},
        )
        change = _changes(diff)["modules[TranslatorV2]"]
        assert change["kind"] == "only_in_current"

    async def test_rows_without_a_name_are_matched_by_position(self, server: FastMCP) -> None:
        diff = await _diff(
            server,
            snapshot={"switchableLanguageModels": [{"languageModel": "a"}, {"languageModel": "b"}]},
            live={"switchableLanguageModels": [{"languageModel": "a"}, {"languageModel": "c"}]},
        )
        assert set(_changes(diff)) == {"switchableLanguageModels[1].languageModel"}

    async def test_a_long_value_is_cut_and_says_so(self, server: FastMCP) -> None:
        diff = await _diff(server, snapshot={"explanation": "x" * 1000}, live={"explanation": "y"})
        shown = str(_changes(diff)["explanation"]["snapshot_value"])
        assert len(shown) == 300
        assert shown.endswith("…")

    async def test_more_than_a_hundred_differences_are_counted_and_cut(
        self, server: FastMCP
    ) -> None:
        diff = await _diff(
            server,
            snapshot={"settings": {f"key{n}": 1 for n in range(130)}},
            live={"settings": {f"key{n}": 2 for n in range(130)}},
        )
        assert diff["total_changes"] == 130
        assert diff["truncated"] is True
        assert len(cast(list[Change], diff["changes"])) == 100


class TestWhatARevertWouldUndo:
    async def test_access_and_scope_rules_are_not_restored(self, server: FastMCP) -> None:
        diff = await _diff(
            server,
            snapshot={
                "assistantAccess": [{"id": "a1", "entityType": "GROUP", "entityId": "grp_1"}],
                "scopeRules": [{"title": "Finance", "rule": {"x": 1}}],
            },
            live={
                "assistantAccess": [{"id": "a2", "entityType": "GROUP", "entityId": "grp_2"}],
                "scopeRules": [{"title": "Finance", "rule": {"x": 2}}],
            },
        )
        changes = _changes(diff)
        assert set(changes) == {
            "assistantAccess[GROUP/grp_1]",
            "assistantAccess[GROUP/grp_2]",
            "scopeRules[Finance].rule.x",
        }
        assert not any(change["restored_by_revert"] for change in changes.values())

    async def test_an_mcp_binding_is_restored_unless_it_was_attached_since(
        self, server: FastMCP
    ) -> None:
        diff = await _diff(
            server,
            snapshot={
                "assistantMcpServers": [
                    {
                        "name": "Docs",
                        "mcpServerId": "srv_docs",
                        "isEnabled": True,
                        "tools": [{"name": "search", "isEnabled": True}],
                    },
                    {"name": "Mail", "mcpServerId": "srv_mail", "isEnabled": True},
                ]
            },
            live={
                "assistantMcpServers": [
                    {
                        "name": "Docs (renamed)",
                        "mcpServerId": "srv_docs",
                        "isEnabled": False,
                        "tools": [{"name": "search", "isEnabled": False}],
                    },
                    {"name": "Chat", "mcpServerId": "srv_chat", "isEnabled": True},
                ]
            },
        )
        restored = {path: change["restored_by_revert"] for path, change in _changes(diff).items()}
        assert restored == {
            "assistantMcpServers[srv_docs].name": False,
            "assistantMcpServers[srv_docs].isEnabled": True,
            "assistantMcpServers[srv_docs].tools[search].isEnabled": True,
            "assistantMcpServers[srv_mail]": True,
            "assistantMcpServers[srv_chat]": False,
        }

    async def test_a_module_configuration_is_restored_but_its_name_is_not(
        self, server: FastMCP
    ) -> None:
        diff = await _diff(
            server,
            snapshot={
                "modules": [{"id": "m", "name": "T", "weight": 1, "configuration": {"a": 1}}]
            },
            live={"modules": [{"id": "m", "name": "T", "weight": 2, "configuration": {"a": 2}}]},
        )
        restored = {path: change["restored_by_revert"] for path, change in _changes(diff).items()}
        assert restored == {"modules[T].weight": False, "modules[T].configuration.a": True}


@contextmanager
def _reverting(snapshot: dict[str, object]) -> Generator[tuple[AsyncMock, AsyncMock]]:
    """The platform, recording what `revert_space` writes."""
    update_space = AsyncMock(return_value=_space({}))
    modify_module = AsyncMock(return_value=None)
    with (
        patch.object(Persistence, "get_snapshot", new=AsyncMock(return_value=snapshot)),
        patch(
            "space_config_mcp.contexts.snapshots.manage.snapshot_space",
            new=AsyncMock(
                return_value={"snapshot_id": "cver_pre", "label": "pre", "persisted": True}
            ),
        ),
        patch("unique_sdk.Space.update_space_async", new=update_space),
        patch("unique_sdk.Module.modify_async", new=modify_module),
        patch(
            "unique_sdk.Module.list_async",
            new=AsyncMock(return_value=[SimpleNamespace(id="mod_1", name="TranslatorV2")]),
        ),
        patch("unique_sdk.MCP.list_servers_async", new=AsyncMock(return_value=_CATALOGUE)),
    ):
        yield update_space, modify_module


class TestItAgreesWithRevertSpace:
    """`restored_by_revert` is a claim about `revert_space`, so check it against the real one."""

    async def test_the_flagged_fields_are_the_ones_revert_writes(self, server: FastMCP) -> None:
        # What the API returns for a space, and the live space with every field different.
        snapshot: dict[str, object] = {
            "name": "Old",
            "title": "Old title",
            "explanation": "Old explanation",
            "alert": "Old alert",
            "languageModel": "model_old",
            "allowModelSwitching": True,
            "switchableLanguageModels": [{"displayName": "Old", "languageModel": "model_old"}],
            "isPinned": True,
            "isExternal": True,
            "uiType": "OLD",
            "chatUpload": "ENABLED",
            "settings": {"sidePanel": {"enabled": True}},
            "assistantPrompts": [{"id": "p1", "title": "Old", "prompt": "Old."}],
            "assistantMcpServers": [{"id": "b1", "mcpServerId": "srv_old", "isEnabled": False}],
            "modules": [_module("TranslatorV2", {"a": 1})],
            "scopeRules": [{"title": "Old", "rule": {}}],
            "assistantAccess": [{"id": "x1", "entityType": "USER", "entityId": "usr_old"}],
        }
        live: dict[str, object] = {
            "name": "New",
            "title": "New title",
            "explanation": "New explanation",
            "alert": "New alert",
            "languageModel": "model_new",
            "allowModelSwitching": False,
            "switchableLanguageModels": [{"displayName": "New", "languageModel": "model_new"}],
            "isPinned": False,
            "isExternal": False,
            "uiType": "NEW",
            "chatUpload": "DISABLED",
            "settings": {"sidePanel": {"enabled": False}},
            "assistantPrompts": [{"id": "p2", "title": "New", "prompt": "New."}],
            "assistantMcpServers": [{"id": "b2", "mcpServerId": "srv_new", "isEnabled": True}],
            "modules": [_module("TranslatorV2", {"a": 2})],
            "scopeRules": [{"title": "New", "rule": {}}],
            "assistantAccess": [{"id": "x2", "entityType": "USER", "entityId": "usr_new"}],
        }
        diff = await _diff(server, snapshot=snapshot, live=live)
        flagged_fields = {
            _WRITTEN_AS.get(field, field)
            for field in (
                str(change["path"]).replace("[", ".").split(".")[0]
                for change in cast(list[Change], diff["changes"])
                if change["restored_by_revert"]
            )
        }

        with _reverting(snapshot) as (update_space, modify_module):
            async with Client(server, elicitation_handler=approve) as client:
                await client.call_tool("revert_space", {"snapshot_id": "cver_1"})

        update_call, modify_call = update_space.await_args, modify_module.await_args
        assert update_call is not None
        assert flagged_fields == set(update_call.kwargs) | {"modules"}
        modify_module.assert_awaited_once()
        assert modify_call is not None
        assert modify_call.kwargs["configuration"] == {"a": 1}


class TestItAgreesWithRevertSpaceOnAnUnsetField:
    async def test_an_alert_that_was_unset_is_restored_by_clearing_it(
        self, server: FastMCP
    ) -> None:
        snapshot: dict[str, object] = {"alert": None, "explanation": "Help"}
        live: dict[str, object] = {"alert": "Maintenance", "explanation": "Help"}
        diff = await _diff(server, snapshot=snapshot, live=live)
        assert {path: change["restored_by_revert"] for path, change in _changes(diff).items()} == {
            "alert": True
        }

        with _reverting(snapshot) as (update_space, _modify_module):
            async with Client(server, elicitation_handler=approve) as client:
                await client.call_tool("revert_space", {"snapshot_id": "cver_1"})

        call = update_space.await_args
        assert call is not None
        assert call.kwargs["alert"] is None


class TestItOnlyReads:
    async def test_no_write_reaches_the_platform(self, server: FastMCP) -> None:
        with (
            patch("unique_sdk.Space.update_space_async", new=AsyncMock()) as update_space,
            patch("unique_sdk.Module.modify_async", new=AsyncMock()) as modify_module,
            patch.object(Persistence, "save_snapshot", new=AsyncMock()) as save_snapshot,
        ):
            await _diff(server, snapshot={"name": "Old"}, live={"name": "New"})
        update_space.assert_not_awaited()
        modify_module.assert_not_awaited()
        save_snapshot.assert_not_awaited()

    async def test_a_snapshot_that_is_not_this_spaces_is_refused(self, server: FastMCP) -> None:
        refusal = SpaceConfigError(
            "Snapshot 'cver_9' does not belong to space 'assistant_testspace'"
        )
        with (
            patch("unique_sdk.Space.get_space_async", new=AsyncMock(return_value=_space({}))),
            patch.object(Persistence, "get_snapshot", new=AsyncMock(side_effect=refusal)),
        ):
            async with Client(server, elicitation_handler=approve) as client:
                with pytest.raises(ToolError, match="does not belong to space"):
                    await client.call_tool("diff_snapshot", {"snapshot_id": "cver_9"})
