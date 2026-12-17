"""What `revert_space` and `import_space_config` write, and what they leave out or refuse."""

from collections.abc import Mapping, Sequence
import json
from unittest.mock import AsyncMock

from fastmcp import FastMCP
from fastmcp.client import Client
from fastmcp.exceptions import ToolError
import pytest
import unique_sdk

from tests.answers import approve
from tests.fake_platform import fake_platform
from tests.fake_platform import Platform
from tests.fake_platform import SPACE
from tests.offline_server import build_server

_VALID = {"TranslationConfig": {"temperatureTranslation": 0.5}}
_INVALID = {"TranslationConfig": {"temperatureTranslation": 5}}
type Config = dict[str, object]


@pytest.fixture(autouse=True)
def identity_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "true")
    monkeypatch.setenv("UNIQUE_AUTH_USER_ID", "user-test")
    monkeypatch.setenv("UNIQUE_AUTH_COMPANY_ID", "company-test")
    monkeypatch.setenv("UNIQUE_AUTH_ASSISTANT_ID", SPACE)
    monkeypatch.delenv("ZITADEL_BASE_URL", raising=False)


@pytest.fixture
def server() -> FastMCP:
    return build_server(auth_settings=None)


def _module(name: str, configuration: object, module_id: str = "source_id") -> Config:
    return {"id": module_id, "name": name, "configuration": configuration}


async def _call(server: FastMCP, tool: str, arguments: Config) -> Config:
    async with Client(server, elicitation_handler=approve) as client:
        result = await client.call_tool(tool, arguments)
    assert result.structured_content is not None
    return result.structured_content


async def _revert(
    server: FastMCP, snapshot: Mapping[str, object], *, modules: Sequence[tuple[str, str]] = ()
) -> tuple[Platform, Config]:
    with fake_platform(snapshot=snapshot, modules=modules) as fake:
        done = await _call(server, "revert_space", {"snapshot_id": "cver_1"})
    return fake, done


async def _import(
    server: FastMCP, config: Mapping[str, object], *, modules: Sequence[tuple[str, str]] = ()
) -> tuple[Platform, Config]:
    with fake_platform(modules=modules) as fake:
        done = await _call(server, "import_space_config", {"config_json": json.dumps(config)})
    return fake, done


class TestImportFindsModulesByName:
    async def test_a_module_is_written_by_name_not_by_the_exporting_spaces_id(
        self, server: FastMCP
    ) -> None:
        config = {"modules": [_module("TranslatorV2", _VALID, "id_in_the_other_space")]}
        platform, done = await _import(server, config, modules=[("live_1", "TranslatorV2")])
        assert platform.modules_written == {"live_1": _VALID}
        assert done["modules_applied"] == ["TranslatorV2"]
        assert done["modules_skipped"] == []

    async def test_a_module_the_space_does_not_have_is_skipped_and_named(
        self, server: FastMCP
    ) -> None:
        config = {"modules": [_module("TranslatorV2", _VALID), _module("Gone", {"a": 1})]}
        platform, done = await _import(server, config, modules=[("live_1", "TranslatorV2")])
        assert platform.modules_written == {"live_1": _VALID}
        assert done["modules_applied"] == ["TranslatorV2"]
        assert done["modules_skipped"] == ["Gone: this space has no module of that name"]

    async def test_two_modules_of_one_name_are_not_guessed_between(self, server: FastMCP) -> None:
        config = {"modules": [_module("TranslatorV2", _VALID)]}
        platform, done = await _import(
            server, config, modules=[("live_1", "TranslatorV2"), ("live_2", "TranslatorV2")]
        )
        platform.modify_module.assert_not_awaited()
        assert done["modules_skipped"] == [
            "TranslatorV2: this space has 2 modules of that name, so none is written"
        ]

    async def test_a_module_listed_twice_is_written_once(self, server: FastMCP) -> None:
        config = {
            "modules": [_module("TranslatorV2", _VALID), _module("TranslatorV2", {"a": 1}, "other")]
        }
        platform, done = await _import(server, config, modules=[("live_1", "TranslatorV2")])
        assert platform.modules_written == {"live_1": _VALID}
        assert done["modules_skipped"] == ["TranslatorV2: listed twice, the first one is used"]

    async def test_a_module_with_no_configuration_is_ignored_without_asking_for_the_modules(
        self, server: FastMCP
    ) -> None:
        config = {"modules": [_module("TranslatorV2", None)]}
        platform, done = await _import(server, config, modules=[("live_1", "TranslatorV2")])
        platform.list_modules.assert_not_awaited()
        platform.modify_module.assert_not_awaited()
        assert done["modules_applied"] == []
        assert done["modules_skipped"] == []


class TestRevertFindsModulesById:
    async def test_a_module_is_written_back_to_the_module_it_had(self, server: FastMCP) -> None:
        snapshot = {"name": "Old", "modules": [_module("TranslatorV2", _VALID, "mod_1")]}
        platform, done = await _revert(server, snapshot, modules=[("mod_1", "TranslatorV2")])
        assert platform.modules_written == {"mod_1": _VALID}
        assert done["modules_applied"] == ["TranslatorV2"]

    async def test_a_module_removed_since_is_skipped_and_the_space_still_reverted(
        self, server: FastMCP
    ) -> None:
        snapshot = {"name": "Old", "modules": [_module("TranslatorV2", _VALID, "mod_1")]}
        platform, done = await _revert(server, snapshot, modules=[("mod_9", "TranslatorV2")])
        platform.modify_module.assert_not_awaited()
        assert platform.written["name"] == "Old"
        assert done["modules_skipped"] == ["TranslatorV2: it is not in this space any more"]

    async def test_a_module_without_an_id_is_skipped(self, server: FastMCP) -> None:
        module: Config = {"name": "TranslatorV2", "configuration": _VALID}
        platform, done = await _revert(
            server, {"modules": [module]}, modules=[("mod_1", "TranslatorV2")]
        )
        platform.modify_module.assert_not_awaited()
        assert done["modules_skipped"] == ["TranslatorV2: it has no id to find it by"]


class TestARefusedConfigurationChangesNothing:
    async def test_a_module_that_fails_validation_stops_the_import_before_any_write(
        self, server: FastMCP
    ) -> None:
        config = {
            "name": "Imported",
            "modules": [_module("SwappableIntelligence", {}), _module("TranslatorV2", _INVALID)],
        }
        with (
            fake_platform(
                modules=[("live_1", "SwappableIntelligence"), ("live_2", "TranslatorV2")]
            ) as platform,
            pytest.raises(ToolError, match="TranslatorV2.*failed validation"),
        ):
            await _call(server, "import_space_config", {"config_json": json.dumps(config)})
        platform.assert_nothing_written()

    async def test_a_snapshot_whose_module_fails_validation_stops_the_revert_before_any_write(
        self, server: FastMCP
    ) -> None:
        snapshot = {"name": "Old", "modules": [_module("TranslatorV2", _INVALID, "mod_1")]}
        with (
            fake_platform(snapshot=snapshot, modules=[("mod_1", "TranslatorV2")]) as platform,
            pytest.raises(ToolError, match="failed validation"),
        ):
            await _call(server, "revert_space", {"snapshot_id": "cver_1"})
        platform.assert_nothing_written()

    @pytest.mark.parametrize(
        ("fields", "complaint"),
        [
            ({"modules": "TranslatorV2"}, r"modules must be a list\."),
            ({"modules": ["TranslatorV2"]}, r"modules\[0\] must be an object\."),
            (
                {"modules": [_module("TranslatorV2", "not an object")]},
                r"modules\[0\]\.configuration must be an object\.",
            ),
            ({"assistantPrompts": "Ask me"}, r"assistantPrompts must be a list\."),
            (
                {"assistantPrompts": [{"title": "T"}]},
                r"assistantPrompts\[0\] needs a title and a prompt\.",
            ),
            (
                {"assistantPrompts": [{"title": "", "prompt": "P"}]},
                r"assistantPrompts\[0\] needs a title and a prompt\.",
            ),
        ],
    )
    async def test_a_malformed_field_is_refused_before_a_snapshot_or_a_write(
        self, server: FastMCP, fields: Config, complaint: str
    ) -> None:
        config = {"name": "Imported", **fields}
        with (
            fake_platform(modules=[("live_1", "TranslatorV2")]) as platform,
            pytest.raises(ToolError, match=complaint),
        ):
            await _call(server, "import_space_config", {"config_json": json.dumps(config)})
        platform.assert_nothing_written()


class TestAWriteThatFailsHalfway:
    async def test_the_error_says_what_was_written_and_what_was_not(self, server: FastMCP) -> None:
        config = {"modules": [_module(name, _VALID) for name in ("A", "B", "C")]}
        modify = AsyncMock(side_effect=[None, unique_sdk.APIError("boom"), None])
        with (
            fake_platform(
                modules=[("id_a", "A"), ("id_b", "B"), ("id_c", "C")], modify_module=modify
            ) as platform,
            pytest.raises(ToolError) as raised,
        ):
            await _call(server, "import_space_config", {"config_json": json.dumps(config)})
        message = str(raised.value)
        assert "Writing the configuration of B failed" in message
        assert "boom" in message
        assert "Written before it: the space's own fields, A." in message
        assert "Not written: B, C." in message
        assert "The state before is in snapshot cver_pre." in message
        platform.update_space.assert_awaited_once()
        assert modify.await_count == 2

    async def test_the_error_says_when_no_snapshot_could_be_stored(self, server: FastMCP) -> None:
        config = {"modules": [_module("A", _VALID)]}
        modify = AsyncMock(side_effect=unique_sdk.APIError("boom"))
        with (
            fake_platform(modules=[("id_a", "A")], modify_module=modify, persisted=False),
            pytest.raises(ToolError) as raised,
        ):
            await _call(server, "import_space_config", {"config_json": json.dumps(config)})
        assert "No snapshot of the state before could be stored." in str(raised.value)
        assert "snapshot cver_pre" not in str(raised.value)


class TestPromptsAndModelsGoOutAsTheApiTakesThem:
    async def test_a_prompt_loses_the_key_a_read_adds_and_keeps_its_id(
        self, server: FastMCP
    ) -> None:
        snapshot = {
            "assistantPrompts": [
                {"id": "p1", "object": "assistant-prompt", "title": "T", "prompt": "P", "order": 0},
                {"title": "No id", "prompt": "Q"},
            ]
        }
        platform, _ = await _revert(server, snapshot)
        assert platform.written["assistantPrompts"] == [
            {"id": "p1", "title": "T", "prompt": "P", "order": 0},
            {"title": "No id", "prompt": "Q"},
        ]

    async def test_an_empty_prompt_list_is_written_to_remove_every_prompt(
        self, server: FastMCP
    ) -> None:
        platform, _ = await _revert(server, {"assistantPrompts": []})
        assert platform.written["assistantPrompts"] == []

    async def test_switchable_models_go_out_as_they_were_read(self, server: FastMCP) -> None:
        models = [
            {"displayName": "A", "languageModel": "M", "temperature": 0.2},
            {"displayName": "B", "languageModel": {"name": "N"}},
        ]
        platform, _ = await _revert(server, {"switchableLanguageModels": models})
        assert platform.written["switchableLanguageModels"] == models


class TestAnUnsetAlertIsPutBack:
    async def test_a_snapshot_with_no_alert_or_explanation_clears_them(
        self, server: FastMCP
    ) -> None:
        platform, _ = await _revert(server, {"name": "Old", "alert": None, "explanation": None})
        assert platform.written["alert"] is None
        assert platform.written["explanation"] is None

    async def test_a_snapshot_with_an_alert_writes_it(self, server: FastMCP) -> None:
        platform, _ = await _revert(server, {"alert": "Maintenance", "explanation": "Help"})
        assert platform.written["alert"] == "Maintenance"
        assert platform.written["explanation"] == "Help"

    async def test_a_config_without_the_keys_leaves_them_alone(self, server: FastMCP) -> None:
        platform, _ = await _revert(server, {"name": "Old"})
        assert "alert" not in platform.written
        assert "explanation" not in platform.written

    async def test_a_value_that_is_not_text_is_not_written(self, server: FastMCP) -> None:
        platform, _ = await _revert(server, {"name": "Old", "alert": 5, "explanation": ["x"]})
        assert "alert" not in platform.written
        assert "explanation" not in platform.written
