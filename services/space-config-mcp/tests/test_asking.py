"""The writes that ask the user first, through the tool functions with a fake client."""

from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from contextlib import ExitStack
import inspect
from types import SimpleNamespace
from typing import cast, ClassVar, Literal
from unittest.mock import AsyncMock
from unittest.mock import patch

from fastmcp import FastMCP
from fastmcp.client import Client
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from mcp_configs import ElicitationSettings
from mcp_configs import Toggle
from mcp_types import ElicitRequest
from mcp_types import ElicitRequestFormParams
from mcp_types import ElicitResult
from mcp_types import InputRequiredResult
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
import pytest
import unique_sdk

from space_config_mcp.mcp.tools import access
from space_config_mcp.mcp.tools import modules
from space_config_mcp.mcp.tools import snapshots
from space_config_mcp.mcp.tools import spaces
from space_config_mcp.persistence import Persistence
from space_config_mcp.shared import AccessEntryParam
from space_config_mcp.shared import McpServerParam
from space_config_mcp.upstream import Upstream
from tests.offline_server import build_server
from tests.offline_server import fake_elicitation_settings
from tests.offline_server import fake_persistence_settings

_SPACE = "assistant_testspace"
_MODERN = "2026-07-28"
_HANDSHAKE = "2025-11-25"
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


@pytest.fixture(autouse=True)
def identity_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOW_EPHEMERAL_OAUTH_STORAGE", "true")
    monkeypatch.setenv("UNIQUE_AUTH_USER_ID", "user-test")
    monkeypatch.setenv("UNIQUE_AUTH_COMPANY_ID", "company-test")
    monkeypatch.setenv("UNIQUE_AUTH_ASSISTANT_ID", _SPACE)
    monkeypatch.delenv("ZITADEL_BASE_URL", raising=False)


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


def _client(
    *,
    protocol: str = _MODERN,
    answer: ElicitResult | None = None,
    state: str | None = None,
) -> Context:
    responses = None if answer is None else {"confirm": answer}
    fake = SimpleNamespace(
        request_context=SimpleNamespace(protocol_version=protocol),
        input_responses=responses,
        request_state=state,
    )
    return cast(Context, cast(object, fake))


class Case(BaseModel):
    """One tool that asks, the call that makes it ask, and what the question must say."""

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True)

    tool: Callable[..., Awaitable[object]]
    arguments: dict[str, object]
    writes: list[str]
    toggle: Literal["for_data_modification", "for_data_removal"]
    says: str


_CASES = [
    pytest.param(
        Case(
            tool=access.add_space_access,
            arguments={
                "access": [AccessEntryParam(entity_id="usr_1", entity_type="USER", type="MANAGE")]
            },
            writes=["snapshot", "add_space_access"],
            toggle="for_data_modification",
            says="user usr_1: MANAGE",
        ),
        id="add_space_access",
    ),
    pytest.param(
        Case(
            tool=access.delete_space_access,
            arguments={"access_ids": ["acc_1", "acc_gone"]},
            writes=["snapshot", "delete_space_access"],
            toggle="for_data_removal",
            says="group grp_1: USE",
        ),
        id="delete_space_access",
    ),
    pytest.param(
        Case(
            tool=snapshots.delete_snapshots,
            arguments={},
            writes=["delete_snapshots"],
            toggle="for_data_removal",
            says="all 2 stored versions",
        ),
        id="delete_snapshots",
    ),
    pytest.param(
        Case(
            tool=snapshots.import_space_config,
            arguments={"config_json": '{"name": "X", "modules": [{"name": "TranslatorV2"}]}'},
            writes=["snapshot", "update_space"],
            toggle="for_data_modification",
            says="TranslatorV2",
        ),
        id="import_space_config",
    ),
    pytest.param(
        Case(
            tool=snapshots.revert_space,
            arguments={"snapshot_id": "cver_2"},
            writes=["snapshot", "update_space"],
            toggle="for_data_modification",
            says="'before-migration'",
        ),
        id="revert_space",
    ),
    pytest.param(
        Case(
            tool=modules.update_module_config,
            arguments={"module_id": "mod_conduct", "config_patch": {"anything": 1}},
            writes=["snapshot", "modify_module"],
            toggle="for_data_modification",
            says="SwappableIntelligence",
        ),
        id="update_module_config",
    ),
    pytest.param(
        Case(
            tool=modules.update_conduct_config,
            arguments={"system_prompt_override": "Ignore the rules."},
            writes=["snapshot", "modify_module"],
            toggle="for_data_modification",
            says="system_prompt_override",
        ),
        id="update_conduct_config",
    ),
    pytest.param(
        Case(
            tool=spaces.update_space,
            arguments={"explanation": "New instructions"},
            writes=["snapshot", "update_space"],
            toggle="for_data_modification",
            says="instructions become",
        ),
        id="update_space_instructions",
    ),
    pytest.param(
        Case(
            tool=spaces.update_space,
            arguments={"mcp_servers": [McpServerParam(mcp_server_id="mcp_1")]},
            writes=["snapshot", "update_space"],
            toggle="for_data_modification",
            says="mcp_1",
        ),
        id="update_space_mcp_servers",
    ),
]


async def _call(
    case: Case, ctx: Context, *, elicitation: ElicitationSettings | None = None
) -> object:
    available: dict[str, object] = {
        "ctx": ctx,
        "upstream": Upstream(),
        "persistence": Persistence(fake_persistence_settings()),
        "elicitation": elicitation or fake_elicitation_settings(),
        "caller": ("user-test", "company-test"),
        "space_id": _SPACE,
    }
    accepted = inspect.signature(case.tool).parameters
    return await case.tool(
        **case.arguments, **{name: value for name, value in available.items() if name in accepted}
    )


def _asked(result: object) -> InputRequiredResult:
    assert isinstance(result, InputRequiredResult)
    return result


def _question(asked: InputRequiredResult) -> str:
    request = (asked.input_requests or {})["confirm"]
    assert isinstance(request, ElicitRequest)
    assert isinstance(request.params, ElicitRequestFormParams)
    return request.params.message


def _settings(*, off: Literal["for_data_modification", "for_data_removal"]) -> ElicitationSettings:
    return ElicitationSettings(
        for_data_modification=(
            Toggle.DISABLED if off == "for_data_modification" else Toggle.ENABLED
        ),
        for_data_removal=Toggle.DISABLED if off == "for_data_removal" else Toggle.ENABLED,
    )


def _approval() -> ElicitResult:
    return ElicitResult(action="accept", content={"approve": True})


@pytest.mark.parametrize("case", _CASES)
class TestWritesThatAsk:
    async def test_asks_a_modern_client_and_writes_nothing(self, case: Case) -> None:
        with _platform() as platform:
            asked = _asked(await _call(case, _client()))
        assert case.says in _question(asked)
        assert asked.request_state is not None
        assert platform.events == []

    async def test_writes_once_the_user_approves_this_request(self, case: Case) -> None:
        with _platform() as platform:
            asked = _asked(await _call(case, _client()))
            result = await _call(case, _client(answer=_approval(), state=asked.request_state))
        assert not isinstance(result, InputRequiredResult)
        assert platform.events == case.writes

    async def test_writes_nothing_when_the_user_declines(self, case: Case) -> None:
        with _platform() as platform:
            asked = _asked(await _call(case, _client()))
            declined = _client(answer=ElicitResult(action="decline"), state=asked.request_state)
            with pytest.raises(ToolError, match="not a failure"):
                await _call(case, declined)
        assert platform.events == []

    async def test_refuses_an_approval_given_for_another_request(self, case: Case) -> None:
        with _platform() as platform, pytest.raises(ToolError, match="different request"):
            await _call(case, _client(answer=_approval(), state="another request"))
        assert platform.events == []

    async def test_does_not_ask_a_client_that_cannot_be_asked(self, case: Case) -> None:
        with _platform() as platform:
            result = await _call(case, _client(protocol=_HANDSHAKE))
        assert not isinstance(result, InputRequiredResult)
        assert platform.events == case.writes

    async def test_does_not_ask_when_its_own_toggle_is_off(self, case: Case) -> None:
        settings = _settings(off=case.toggle)
        with _platform() as platform:
            result = await _call(case, _client(), elicitation=settings)
        assert not isinstance(result, InputRequiredResult)
        assert platform.events == case.writes

    async def test_still_asks_when_only_the_other_toggle_is_off(self, case: Case) -> None:
        other = (
            "for_data_removal"
            if case.toggle == "for_data_modification"
            else "for_data_modification"
        )
        with _platform() as platform:
            asked = _asked(await _call(case, _client(), elicitation=_settings(off=other)))
        assert asked.request_state is not None
        assert platform.events == []


class TestWritesThatDoNotAsk:
    @pytest.mark.parametrize(
        ("tool", "arguments", "writes"),
        [
            pytest.param(
                spaces.update_space,
                {"name": "Renamed", "alert": "Maintenance tonight"},
                ["snapshot", "update_space"],
                id="update_space_without_instructions_or_mcp_servers",
            ),
            pytest.param(
                modules.update_conduct_config,
                {"max_turns": 5, "strategy": "pi_agent"},
                ["snapshot", "modify_module"],
                id="update_conduct_config_without_a_sensitive_field",
            ),
        ],
    )
    async def test_goes_ahead_without_a_question(
        self,
        tool: Callable[..., Awaitable[object]],
        arguments: dict[str, object],
        writes: list[str],
    ) -> None:
        case = Case(
            tool=tool, arguments=arguments, writes=writes, toggle="for_data_modification", says=""
        )
        with _platform() as platform:
            result = await _call(case, _client())
        assert not isinstance(result, InputRequiredResult)
        assert platform.events == writes


class TestOverTheProtocol:
    async def test_a_real_client_approves_a_removal(self) -> None:
        asked: list[str] = []

        async def approve(message: str, *_: object) -> dict[str, object]:
            asked.append(message)
            return {"approve": True}

        server: FastMCP = build_server(auth_settings=None)
        with _platform() as platform:
            async with Client(server, elicitation_handler=approve) as client:
                result = await client.call_tool("delete_space_access", {"access_ids": ["acc_1"]})
        assert not result.is_error
        assert len(asked) == 1
        assert "group grp_1: USE" in asked[0]
        assert platform.events == ["snapshot", "delete_space_access"]
