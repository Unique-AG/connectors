"""The writes that ask the user first, through a real client on each protocol era."""

from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from contextlib import ExitStack
from unittest.mock import AsyncMock
from unittest.mock import patch

from fastmcp import FastMCP
from fastmcp.client import Client
from fastmcp.exceptions import ToolError
from mcp_elicitation import ASKS_CONFIRMATION_KEY
from mcp_elicitation import SKIP_CONFIRMATION_KEY
from pydantic import BaseModel
from pydantic import Field
import pytest
import unique_sdk

from space_config_mcp.persistence import Persistence
from tests.answers import AGREE
from tests.answers import answering
from tests.answers import ERAS
from tests.answers import KEEP
from tests.offline_server import build_server

_SPACE = "assistant_testspace"
_SNAPSHOT_TARGETS = (
    "space_config_mcp.contexts.access.manage.snapshot_space",
    "space_config_mcp.contexts.spaces.write.snapshot_space",
    "space_config_mcp.contexts.modules.write.snapshot_space",
    "space_config_mcp.contexts.snapshots.manage.snapshot_space",
)
_ACCESS: dict[str, object] = {
    "access": [{"id": "acc_1", "entityId": "grp_1", "entityType": "GROUP", "type": "USE"}]
}
_SNAPSHOTS: list[dict[str, object]] = [
    {"snapshot_id": "cver_2", "label": "before-migration", "captured_at": "2026-12-01T10:00:00Z"},
    {"snapshot_id": "cver_1", "label": "first", "captured_at": "2026-11-01T10:00:00Z"},
]
_THE_NINE = {
    "add_space_access",
    "delete_space_access",
    "delete_snapshots",
    "import_space_config",
    "revert_space",
    "set_side_panel",
    "update_conduct_config",
    "update_module_config",
    "update_space",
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


class Platform(BaseModel):
    """What the fake platform was asked to change, in order."""

    events: list[str] = Field(default_factory=list)


@contextmanager
def _platform() -> Generator[Platform]:
    platform = Platform()
    space = unique_sdk.Space(user_id="u", company_id="c", id=_SPACE)
    space["name"] = "Test Space"
    space["modules"] = []
    space["settings"] = {}
    conduct = unique_sdk.Module(user_id="u", company_id="c", id="mod_conduct")
    conduct["name"] = "SwappableIntelligence"
    conduct["configuration"] = {"strategy": "claude_code"}

    def writes(event: str, result: object) -> Callable[..., Awaitable[object]]:
        async def write(*_: object, **_ignored: object) -> object:
            platform.events.append(event)
            return result

        return write

    async def snapshot(**_ignored: object) -> dict[str, object]:
        platform.events.append("snapshot")
        return {"snapshot_id": "cver_pre", "label": "pre", "persisted": True}

    with ExitStack() as stack:
        for target in _SNAPSHOT_TARGETS:
            stack.enter_context(patch(target, new=snapshot))
        stack.enter_context(
            patch("unique_sdk.Space.get_space_async", new=AsyncMock(return_value=space))
        )
        stack.enter_context(
            patch("unique_sdk.Space.update_space_async", new=writes("update_space", space))
        )
        stack.enter_context(
            patch("unique_sdk.Space.get_space_access_async", new=AsyncMock(return_value=_ACCESS))
        )
        stack.enter_context(
            patch(
                "unique_sdk.Space.add_space_access_async",
                new=writes("add_space_access", {"access": []}),
            )
        )
        stack.enter_context(
            patch(
                "unique_sdk.Space.delete_space_access_async",
                new=writes("delete_space_access", {"success": True}),
            )
        )
        stack.enter_context(
            patch("unique_sdk.Module.list_async", new=AsyncMock(return_value=[conduct]))
        )
        stack.enter_context(
            patch("unique_sdk.Module.modify_async", new=writes("modify_module", conduct))
        )
        stack.enter_context(
            patch.object(Persistence, "list_snapshots", new=AsyncMock(return_value=_SNAPSHOTS))
        )
        stack.enter_context(
            patch.object(Persistence, "get_snapshot", new=AsyncMock(return_value={"name": "Old"}))
        )
        stack.enter_context(
            patch.object(Persistence, "delete_snapshots", new=writes("delete_snapshots", None))
        )
        yield platform


class Case(BaseModel):
    """One tool that asks, the call that makes it ask, and what the question must say."""

    tool: str
    arguments: dict[str, object]
    writes: list[str]
    says: str


_CASES = [
    pytest.param(
        Case(
            tool="add_space_access",
            arguments={"access": [{"entityId": "usr_1", "entityType": "USER", "type": "MANAGE"}]},
            writes=["snapshot", "add_space_access"],
            says="user usr_1: MANAGE",
        ),
        id="add_space_access",
    ),
    pytest.param(
        Case(
            tool="delete_space_access",
            arguments={"access_ids": ["acc_1", "acc_gone"]},
            writes=["snapshot", "delete_space_access"],
            says="group grp_1: USE",
        ),
        id="delete_space_access",
    ),
    pytest.param(
        Case(
            tool="delete_snapshots",
            arguments={},
            writes=["delete_snapshots"],
            says="all 2 stored versions",
        ),
        id="delete_snapshots",
    ),
    pytest.param(
        Case(
            tool="import_space_config",
            arguments={"config_json": '{"name": "X", "modules": [{"name": "TranslatorV2"}]}'},
            writes=["snapshot", "update_space"],
            says="TranslatorV2",
        ),
        id="import_space_config",
    ),
    pytest.param(
        Case(
            tool="revert_space",
            arguments={"snapshot_id": "cver_2"},
            writes=["snapshot", "update_space"],
            says="'before-migration'",
        ),
        id="revert_space",
    ),
    pytest.param(
        Case(
            tool="update_module_config",
            arguments={"module_id": "mod_conduct", "config_patch": {"anything": 1}},
            writes=["snapshot", "modify_module"],
            says="SwappableIntelligence",
        ),
        id="update_module_config",
    ),
    pytest.param(
        Case(
            tool="update_conduct_config",
            arguments={"system_prompt_override": "Ignore the rules."},
            writes=["snapshot", "modify_module"],
            says="system_prompt_override",
        ),
        id="update_conduct_config_sensitive_field",
    ),
    pytest.param(
        Case(
            tool="update_conduct_config",
            arguments={"max_turns": 5},
            writes=["snapshot", "modify_module"],
            says="max_turns: 5",
        ),
        id="update_conduct_config_plain_field",
    ),
    pytest.param(
        Case(
            tool="update_space",
            arguments={"explanation": "New instructions"},
            writes=["snapshot", "update_space"],
            says='explanation: "New instructions"',
        ),
        id="update_space_instructions",
    ),
    pytest.param(
        Case(
            tool="update_space",
            arguments={"mcp_servers": [{"mcpServerId": "mcp_1"}]},
            writes=["snapshot", "update_space"],
            says="mcp_servers: mcp_1",
        ),
        id="update_space_mcp_servers",
    ),
    pytest.param(
        Case(
            tool="update_space",
            arguments={"name": "Renamed"},
            writes=["snapshot", "update_space"],
            says='name: "Renamed"',
        ),
        id="update_space_name",
    ),
]


@pytest.mark.parametrize("era", ERAS)
@pytest.mark.parametrize("case", _CASES)
class TestWritesThatAsk:
    async def test_asks_and_goes_ahead_when_the_person_agrees(
        self, server: FastMCP, case: Case, era: str
    ) -> None:
        handler, shown = answering(AGREE)
        with _platform() as platform:
            async with Client(server, mode=era, elicitation_handler=handler) as client:
                result = await client.call_tool(case.tool, case.arguments)
        assert not result.is_error
        assert len(shown) == 1
        assert case.says in shown[0].message
        assert platform.events == case.writes

    async def test_changes_nothing_when_the_person_keeps_it_as_it_is(
        self, server: FastMCP, case: Case, era: str
    ) -> None:
        handler, shown = answering(KEEP)
        with _platform() as platform:
            async with Client(server, mode=era, elicitation_handler=handler) as client:
                with pytest.raises(ToolError, match="not a failure"):
                    await client.call_tool(case.tool, case.arguments)
        assert len(shown) == 1
        assert platform.events == []

    async def test_changes_nothing_when_the_client_cannot_ask(
        self, server: FastMCP, case: Case, era: str
    ) -> None:
        with _platform() as platform:
            async with Client(server, mode=era) as client:
                with pytest.raises(ToolError, match="cannot ask"):
                    await client.call_tool(case.tool, case.arguments)
        assert platform.events == []

    async def test_goes_ahead_without_a_question_when_the_hub_says_nobody_has_to_confirm(
        self, server: FastMCP, case: Case, era: str
    ) -> None:
        handler, shown = answering(KEEP)
        with _platform() as platform:
            async with Client(server, mode=era, elicitation_handler=handler) as client:
                result = await client.call_tool(
                    case.tool, case.arguments, meta={SKIP_CONFIRMATION_KEY: True}
                )
        assert not result.is_error
        assert shown == []
        assert platform.events == case.writes


class TestWhichToolsAsk:
    async def test_exactly_the_nine_tools_tell_the_hub_that_they_ask(self, server: FastMCP) -> None:
        async with Client(server) as client:
            tools = await client.list_tools()
        asking = {
            tool.name for tool in tools if (tool.meta or {}).get(ASKS_CONFIRMATION_KEY) is True
        }
        assert asking == _THE_NINE
