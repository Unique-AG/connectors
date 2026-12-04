"""Offline tests for the QA playbook: a fake Unique API stands in for the gateway."""

from pathlib import Path
from typing import Any

import pytest
import unique_sdk

from scripts.qa import chat
from scripts.qa.chat import Approval, ToolCall, Turn, agreeing_content, bare_tool_name, run_turn
from scripts.qa.run import read_env
from scripts.qa.scenarios import SCENARIOS, People, asked_about, called

KNOWN = frozenset({"outlook_draft_mail", "outlook_list_mail", "get_me"})
PEOPLE = People(
    mia="mia@dogfood.test",
    anna="anna@dogfood.test",
    tom="tom@dogfood.test",
    shared="shared@dogfood.test",
    admin="admin@dogfood.test",
    run="1126-101010",
)


def turn_with(*calls: ToolCall, approvals: tuple[Approval, ...] = ()) -> Turn:
    return Turn("chat", "msg", "done", approvals, calls, "messages/tools")


class TestAgreeingContent:
    def test_picks_the_first_enum_choice(self) -> None:
        schema = {
            "type": "object",
            "properties": {"value": {"type": "string", "enum": ["Yes, create", "No"]}},
        }

        assert agreeing_content(schema) == {"value": "Yes, create"}

    def test_picks_the_first_titled_choice(self) -> None:
        schema = {
            "properties": {"value": {"oneOf": [{"const": "agree", "title": "A"}, {"const": "no"}]}}
        }

        assert agreeing_content(schema) == {"value": "agree"}

    def test_returns_none_for_an_empty_schema(self) -> None:
        assert agreeing_content({"type": "object", "properties": {}}) is None
        assert agreeing_content(None) is None

    def test_refuses_a_free_text_field(self) -> None:
        with pytest.raises(ValueError, match="no choice"):
            agreeing_content({"properties": {"reason": {"type": "string"}}})


class TestBareToolName:
    def test_strips_the_server_id_prefix(self) -> None:
        assert bare_tool_name("cm1x9srv_outlook_draft_mail", KNOWN) == "outlook_draft_mail"

    def test_keeps_a_name_it_does_not_know(self) -> None:
        assert bare_tool_name("web_search", KNOWN) == "web_search"


class TestChecks:
    def test_called_passes_when_an_argument_matches(self) -> None:
        turn = turn_with(ToolCall("outlook_draft_mail", {"mailbox": "shared@dogfood.test"}, None))

        assert (
            called("outlook_draft_mail", mailbox=lambda v: v == "shared@dogfood.test")(turn, PEOPLE)
            == []
        )

    def test_called_names_the_missing_tool(self) -> None:
        problems = called("outlook_draft_mail")(turn_with(ToolCall("get_me", {}, None)), PEOPLE)

        assert problems == ["outlook_draft_mail was not called; calls: ['get_me']"]

    def test_asked_about_ignores_the_chat_confirmation(self) -> None:
        approval = Approval(
            "outlook_draft_mail", "INTERNAL_TOOL", "Allow shared@dogfood.test?", None
        )

        assert asked_about("outlook_draft_mail", lambda p: p.shared)(
            turn_with(approvals=(approval,)), PEOPLE
        )

    def test_asked_about_reads_the_server_question(self) -> None:
        approval = Approval(
            "outlook_draft_mail", "MCP_SERVER", "Create a draft in 'shared@dogfood.test'?", None
        )

        assert (
            asked_about("outlook_draft_mail", lambda p: p.shared)(
                turn_with(approvals=(approval,)), PEOPLE
            )
            == []
        )


class TestScenarios:
    def test_ids_are_unique(self) -> None:
        ids = [scenario.id for scenario in SCENARIOS]

        assert len(ids) == len(set(ids))

    def test_every_tool_exists_in_the_server(self) -> None:
        tools = {path.stem for path in Path("src/office_365_mcp/tools").glob("*.py")}

        assert {t for s in SCENARIOS for t in s.tools} <= tools

    def test_every_write_cleans_up(self) -> None:
        assert all(s.cleanup for s in SCENARIOS if s.writes)


class TestReadEnv:
    def test_reads_key_values_and_skips_comments(self, tmp_path: Path) -> None:
        env = tmp_path / "env"
        env.write_text("# note\nexport UNIQUE_APP_ID='app'\nSEED_UPNS=a,b,c\n", encoding="utf-8")

        assert read_env([env, tmp_path / "missing"]) == {
            "UNIQUE_APP_ID": "app",
            "SEED_UPNS": "a,b,c",
        }


class FakeGateway:
    def __init__(self) -> None:
        self.polls = 0
        self.responses: list[dict[str, Any]] = []

    def create_chat(self, *_: str, **__: Any) -> dict[str, str]:
        return {"id": "chat-1"}

    def create_message(self, *_: str, **params: Any) -> dict[str, str]:
        assert params["autoApproveElicitation"] is False
        return {"id": "user-msg"}

    def get_latest_message(self, *_: str) -> dict[str, Any]:
        self.polls += 1
        done = self.polls >= 2
        return {
            "id": "asst-1",
            "role": "ASSISTANT",
            "text": "Draft made." if done else "",
            "completedAt": "t" if done else None,
        }

    def get_pending_elicitations(self, *_: str) -> dict[str, Any]:
        return {
            "elicitations": [
                {
                    "id": "e1",
                    "chatId": "chat-1",
                    "toolName": "srv_outlook_draft_mail",
                    "source": "MCP_SERVER",
                    "message": "Create a draft?",
                    "schema": {"properties": {"value": {"enum": ["Yes", "No"]}}},
                },
                {
                    "id": "e2",
                    "chatId": "other-chat",
                    "toolName": "srv_outlook_draft_mail",
                    "message": "x",
                },
            ]
        }

    def respond_to_elicitation(self, *_: str, **params: Any) -> dict[str, str]:
        self.responses.append(params)
        return {"status": "ok"}

    def get_message_tools(self, *_: str, **__: Any) -> dict[str, Any]:
        return {
            "data": [
                {
                    "functionName": "srv_outlook_draft_mail",
                    "arguments": {"mailbox": "s"},
                    "response": {"content": "{}"},
                    "roundIndex": 0,
                    "sequenceIndex": 0,
                }
            ]
        }


def test_run_turn_answers_once_and_reads_the_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGateway()
    for name in ("create_chat", "create_message", "get_latest_message"):
        monkeypatch.setattr(unique_sdk.Space, name, getattr(fake, name))
    monkeypatch.setattr(
        unique_sdk.Elicitation, "get_pending_elicitations", fake.get_pending_elicitations
    )
    monkeypatch.setattr(
        unique_sdk.Elicitation, "respond_to_elicitation", fake.respond_to_elicitation
    )
    monkeypatch.setattr(unique_sdk.MessageTool, "get_message_tools", fake.get_message_tools)
    monkeypatch.setattr(chat, "POLL_SECONDS", 0)

    turn = run_turn(
        chat.Identity("u", "c"), assistant_id="a", title="t", prompt="p", known_tools=KNOWN
    )

    assert fake.responses == [
        {"elicitationId": "e1", "action": "ACCEPT", "content": {"value": "Yes"}}
    ]
    assert turn.approvals == (
        Approval("outlook_draft_mail", "MCP_SERVER", "Create a draft?", {"value": "Yes"}),
    )
    assert turn.tool_calls == (ToolCall("outlook_draft_mail", {"mailbox": "s"}, "{}"),)
    assert (turn.text, turn.timed_out, turn.tool_call_source) == (
        "Draft made.",
        False,
        "messages/tools",
    )
