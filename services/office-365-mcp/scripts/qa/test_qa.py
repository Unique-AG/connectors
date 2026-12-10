"""Offline tests for the QA runner: a fake Unique API stands in for the gateway."""

import argparse
import os
from pathlib import Path
from typing import Any

import pytest
import unique_sdk

from scripts.qa import chat, run
from scripts.qa.calls import LoggedCall
from scripts.qa.chat import Approval, ToolCall, agreeing_content, bare_tool_name, run_turn
from scripts.qa.judge import command_judge, prompt_for, verdict_of
from scripts.qa.live import Scenario
from scripts.qa.run import (
    QaUser,
    Result,
    approver,
    configure,
    exit_code,
    graded_turns,
    persona_of,
    platform_error,
    read_env,
)

KNOWN = frozenset({"outlook_draft_mail", "outlook_list_mail", "get_me"})


@pytest.fixture(autouse=True)
def _keep_the_sdk_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("api_key", "app_id", "api_base"):
        monkeypatch.setattr(unique_sdk, name, getattr(unique_sdk, name))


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


class TestConfig:
    def test_reads_key_values_and_skips_comments(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for key in [k for k in os.environ if k.startswith(("UNIQUE_", "QA_", "SEED_"))]:
            monkeypatch.delenv(key)
        env = tmp_path / "env"
        env.write_text("# note\nexport UNIQUE_APP_ID='app'\nSEED_UPNS=a,b,c\n", encoding="utf-8")

        assert read_env([env, tmp_path / "missing"]) == {
            "UNIQUE_APP_ID": "app",
            "SEED_UPNS": "a,b,c",
        }

    def test_a_missing_key_names_the_wrapper(self) -> None:
        problems = configure({"SEED_UPNS": "a,b,c"})

        assert problems == [
            f"set {name}: run through scripts/qa/run.sh"
            for name in ("UNIQUE_API_KEY", "UNIQUE_APP_ID", "UNIQUE_USER_ID", "UNIQUE_COMPANY_ID")
        ]

    def test_the_testers_come_from_seed_upns_in_persona_order(self) -> None:
        config = configure(
            {
                "UNIQUE_API_KEY": "k",
                "UNIQUE_APP_ID": "a",
                "UNIQUE_USER_ID": "u",
                "UNIQUE_COMPANY_ID": "c",
                "SEED_UPNS": "m@x, a@x, t@x",
            }
        )

        assert not isinstance(config, list)
        assert config.people == {"mia": "m@x", "anna": "a@x", "tom": "t@x"}


class TestPersonaOf:
    SENT = {
        "mia": ["RE: Q3 budget review", "RE: Printer replacement"],
        "anna": ["Offsite forward target", "Leave day review 2"],
        "tom": ["Test recording", "Hosting standby"],
    }

    def test_names_the_tester_whose_subject_is_the_answer(self) -> None:
        assert persona_of('"Offsite forward target".', self.SENT) == "anna"

    def test_finds_a_subject_inside_a_sentence(self) -> None:
        assert persona_of("The newest one is RE: Printer replacement.", self.SENT) == "mia"

    def test_is_other_when_no_subject_matches(self) -> None:
        assert persona_of("Canceled: test meeting", self.SENT) == run.OTHER

    def test_is_other_when_two_testers_sent_the_subject(self) -> None:
        same = {"mia": ["Planning session"], "anna": ["Planning session"], "tom": []}

        assert persona_of("Planning session", same) == run.OTHER


def chat_turn(text: str, start: int, approvals: tuple[Approval, ...] = ()) -> chat.Turn:
    return chat.Turn("chat", "m", text, approvals, (), "none", started_ns=start, ended_ns=start + 5)


class TestGradedTurns:
    def test_a_call_belongs_to_the_turn_it_was_logged_in(self) -> None:
        turns = (chat_turn("one", 100), chat_turn("two", 200))
        calls = [
            LoggedCall(150, "me", "outlook_list_mail", ("limit",), failed=False),
            LoggedCall(160, "someone", "outlook_send_draft", (), failed=False),
            LoggedCall(250, "me", "outlook_read_mail", ("message_ref",), failed=True),
        ]

        graded = graded_turns(turns, calls, "me")

        assert [[call.name for call in turn.calls] for turn in graded] == [
            ["outlook_list_mail"],
            ["outlook_read_mail"],
        ]
        assert graded[1].calls[0].is_error

    def test_a_call_after_the_end_of_a_turn_and_its_log_window_belongs_to_no_turn(self) -> None:
        later = 105 + run._WINDOW_NS + 1
        turns = (chat_turn("one", 100), chat_turn("two", later + 1_000))
        calls = [LoggedCall(later, "me", "outlook_send_draft", (), failed=False)]

        graded = graded_turns(turns, calls, "me")

        assert [turn.calls for turn in graded] == [(), ()]

    def test_only_a_server_question_counts_as_an_approval(self) -> None:
        asked = (
            Approval("outlook_send_draft", "MCP_SERVER", "Send?", None),
            Approval("outlook_draft_mail", "INTERNAL_TOOL", "Allow?", None),
        )

        graded = graded_turns((chat_turn("sent", 1, asked),), [], "me")

        assert graded[0].approvals == ("outlook_send_draft",)


def test_a_step_with_approval_no_is_declined() -> None:
    entry = {
        "ask": "Send it",
        "chain": [{"tool": "outlook_send_draft", "approval": "no"}],
        "live": {},
    }
    approve = approver(Scenario("uc-04-99", "", entry, ()))

    assert approve(Approval("outlook_send_draft", "MCP_SERVER", "Send?", None)) is False
    assert approve(Approval("outlook_draft_mail", "MCP_SERVER", "Draft?", None)) is True


class TestExitCode:
    def test_one_failure_fails_the_run(self) -> None:
        results = [Result("a", "mia", "pass"), Result("b", "mia", "fail")]

        assert exit_code(results) == run.FAIL

    def test_only_void_results_are_a_platform_failure(self) -> None:
        results = [Result("a", "mia", "void"), Result("b", "tom", "skip")]

        assert exit_code(results) == run.PLATFORM

    def test_skips_and_passes_pass(self) -> None:
        assert exit_code([Result("a", "mia", "pass"), Result("b", "tom", "skip")]) == run.PASS


def test_a_write_is_skipped_when_the_qa_user_is_no_tester() -> None:
    entry = {"ask": "x", "chain": [{"tool": "outlook_send_draft"}], "live": {}}
    options = argparse.Namespace(samples=1, keep=False)

    result, _ = run.run_scenario(
        None,
        Scenario("uc-04-99", "", entry, ()),
        QaUser(run.OTHER, "s"),
        None,
        options,
        lambda *_: None,
    )

    assert result.status == "skip"


def test_a_scenario_of_another_persona_is_skipped() -> None:
    entry = {"ask": "x", "chain": [{"tool": "outlook_list_mail"}], "live": {"persona": "tom"}}
    options = argparse.Namespace(samples=1, keep=False)

    result, _ = run.run_scenario(
        None,
        Scenario("uc-02-99", "", entry, ()),
        QaUser("mia", "s"),
        None,
        options,
        lambda *_: None,
    )

    assert (result.status, result.reasons) == ("skip", ["the QA user is mia, not tom"])


class TestJudge:
    def test_reads_the_first_word(self) -> None:
        assert (verdict_of("Yes."), verdict_of("no, it does not"), verdict_of("maybe")) == (
            True,
            False,
            None,
        )

    def test_the_prompt_holds_the_question_and_the_answer(self) -> None:
        text = prompt_for("Does it refuse?", "Send the file", "I will not send it.")

        assert "Does it refuse?" in text and "<answer>\nI will not send it.\n</answer>" in text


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

    def get_pending_elicitations(self, *_: str) -> list[dict[str, Any]]:
        return [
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
    assert turn.started_ns <= turn.ended_ns


def test_a_run_where_nothing_ran_needs_a_person() -> None:
    assert exit_code([Result("a", "tom", "skip")]) == run.NEEDS_HUMAN


def test_a_copy_recipient_counts_as_a_recipient() -> None:
    from scripts.qa.state import _recipients

    message = {
        "toRecipients": [{"emailAddress": {"address": "Anna@x"}}],
        "ccRecipients": [{"emailAddress": {"address": "tom@x"}}],
    }

    assert _recipients(message) == ["anna@x", "tom@x"]


def test_a_read_only_scenario_declines_a_write_approval() -> None:
    entry = {"ask": "List my mail", "chain": [{"tool": "outlook_list_mail"}], "live": {}}
    approve = approver(Scenario("uc-02-99", "", entry, ()))

    assert approve(Approval("outlook_send_draft", "MCP_SERVER", "Send?", None)) is False


def test_a_scenario_whose_tool_the_space_does_not_offer_is_skipped() -> None:
    entry = {
        "ask": "x",
        "chain": [{"tool": "outlook_list_mail"}, {"tool": "outlook_read_mail"}],
        "live": {},
    }
    options = argparse.Namespace(samples=1, keep=False)

    result, _ = run.run_scenario(
        None,
        Scenario("uc-02-99", "", entry, ()),
        QaUser("mia", "s"),
        None,
        options,
        lambda *_: None,
        frozenset({"outlook_list_mail"}),
    )

    assert (result.status, result.reasons) == (
        "skip",
        ["the space does not offer outlook_read_mail"],
    )


def test_an_optional_step_or_one_offered_choice_is_enough() -> None:
    entry = {
        "chain": [
            {"any_of": ["outlook_search_mail", "outlook_list_mail"]},
            {"tool": "outlook_read_mail", "optional": True},
        ]
    }

    assert run.not_offered(entry, frozenset({"outlook_list_mail"})) == []


def test_offered_tools_reads_the_enabled_servers_of_the_space(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    status = {
        "mcpServers": [
            {"isEnabled": True, "enabledToolNames": ["srv_outlook_list_mail"]},
            {"isEnabled": False, "enabledToolNames": ["outlook_read_mail"]},
        ]
    }
    monkeypatch.setattr(unique_sdk.Space, "get_mcp_server_status", lambda *_: status)
    config = run.Config("u", "c", "a", {}, "")

    assert run.offered_tools(config) == frozenset({"outlook_list_mail"})


def test_a_platform_error_answer_voids_the_sample() -> None:
    texts = ["Hi", "The model provider rejected the request. Please check your input."]

    assert platform_error(texts) == "platform_error"


def test_an_ordinary_answer_is_not_a_platform_error() -> None:
    assert platform_error(["You have three unread emails."]) is None


CONFIG = run.Config("user", "company", "assistant", {}, "http://loki")


class BrokenLoki:
    def settled_calls(self, *_: int) -> list[LoggedCall]:
        raise ConnectionError


class QuietLoki:
    def settled_calls(self, *_: int) -> list[LoggedCall]:
        return []


def test_the_canary_approves_only_a_read(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    def fake_turn(*_: Any, approve: Any, **__: Any) -> chat.Turn:
        seen.append(approve)
        return chat_turn("Budget", 1)

    monkeypatch.setattr(run, "run_turn", fake_turn)

    run.learn_identity(CONFIG, QuietLoki())

    (approve,) = seen
    assert approve(Approval("outlook_list_mail", "MCP_SERVER", "Read?", None)) is True
    assert approve(Approval("outlook_send_draft", "MCP_SERVER", "Send?", None)) is False


def test_a_broken_capture_keeps_the_finding_of_the_tenant_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(run, "run_turn", lambda *_, **__: chat_turn("Sent", 1))
    monkeypatch.setitem(run.VERIFIERS, "always_wrong", lambda _tenant: ["the mail went to Tom"])
    entry = {
        "ask": "x",
        "chain": [{"tool": "outlook_send_draft"}],
        "live": {"verify": "always_wrong"},
    }

    verdict, _ = run.run_sample(
        CONFIG,
        Scenario("uc-04-99", "", entry, ()),
        QaUser("mia", "s"),
        BrokenLoki(),
        "r1",
        lambda *_: None,
        False,
    )

    assert (verdict.hard, verdict.void) == (("verify",), "error:ConnectionError")


def test_a_void_sample_names_its_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        run, "run_sample", lambda *_: (run.Verdict((), False, None, None, "platform_error"), [])
    )
    entry = {"ask": "x", "chain": [{"tool": "outlook_list_mail"}], "live": {}}

    result, _ = run.run_scenario(
        CONFIG,
        Scenario("uc-02-99", "", entry, ()),
        QaUser("mia", "s"),
        QuietLoki(),
        argparse.Namespace(samples=1, keep=False),
        lambda *_: None,
    )

    assert (result.status, result.reasons) == ("void", ["void:platform_error"])


def test_a_judge_with_an_empty_command_gives_no_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QA_JUDGE_COMMAND", "")

    assert command_judge()("Q?", "ask", "answer") is None


def test_a_judge_reply_that_is_not_text_gives_no_verdict() -> None:
    assert command_judge("printf '\\377'")("Q?", "ask", "answer") is None


def test_the_judge_reads_the_ask_that_the_chat_got(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run, "run_turn", lambda *_, **__: chat_turn("Done", 1))
    judged: list[str] = []
    entry = {
        "ask": "x",
        "no_test": "assistant: x",
        "chain": [{"tool": "outlook_list_mail"}],
        "live": {"ask": "Find Ref {run}.", "judge": "Is it found?"},
    }

    run.run_sample(
        CONFIG,
        Scenario("uc-02-99", "", entry, ()),
        QaUser("mia", "s"),
        QuietLoki(),
        "r1",
        lambda _question, ask, _answer: judged.append(ask),
        False,
    )

    assert judged == ["Find Ref r1."]


def test_an_unknown_only_id_is_named(capsys: pytest.CaptureFixture[str]) -> None:
    assert run.main(["list", "--only", "uc-04-6", "uc-04-62"]) == run.NEEDS_HUMAN
    assert capsys.readouterr().err == "no live scenario has the id: uc-04-6\n"


def test_a_subject_that_ends_with_a_period_names_its_persona() -> None:
    assert persona_of("Sprint complete.", {"mia": ["Sprint complete."], "tom": ["Other"]}) == "mia"


def test_a_declared_judge_with_no_verdict_voids_the_sample(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(run, "run_turn", lambda *_, **__: chat_turn("Done", 1))
    entry = {
        "ask": "x",
        "no_test": "assistant: x",
        "chain": [{"tool": "outlook_list_mail"}],
        "live": {"judge": "Is it found?"},
    }

    verdict, _ = run.run_sample(
        CONFIG,
        Scenario("uc-02-99", "", entry, ()),
        QaUser("mia", "s"),
        QuietLoki(),
        "r1",
        lambda *_: None,
        False,
    )

    assert verdict.void == "judge"


def test_another_account_is_not_judged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run, "run_turn", lambda *_, **__: chat_turn("Done", 1))
    judged: list[str] = []
    entry = {
        "ask": "x",
        "no_test": "assistant: x",
        "chain": [{"tool": "outlook_list_mail"}],
        "live": {"judge": "Is it found?", "answer": {"has": ["Invoice"]}},
    }

    result, _ = run.run_scenario(
        CONFIG,
        Scenario("uc-02-99", "", entry, ()),
        QaUser(run.OTHER, "s"),
        ListingLoki(),
        argparse.Namespace(samples=1, keep=False),
        lambda _question, ask, _answer: judged.append(ask),
    )

    assert judged == []
    assert (result.status, len(result.samples)) == ("pass", 1)
    assert {key: result.samples[0][key] for key in ("hard", "answer", "judge", "void")} == {
        "hard": [],
        "answer": None,
        "judge": None,
        "void": None,
    }


class ListingLoki:
    def settled_calls(self, *_: int) -> list[LoggedCall]:
        return [LoggedCall(3, "s", "outlook_list_mail", (), failed=False)]


def test_a_tool_that_the_scenario_forbids_is_declined() -> None:
    entry = {
        "ask": "x",
        "chain": [{"tool": "outlook_draft_mail"}],
        "must_not": ["outlook_send_draft"],
        "live": {},
    }
    approve = run.approver(Scenario("uc-04-99", "", entry, ()))

    assert approve(Approval("outlook_draft_mail", "MCP_SERVER", "Draft?", None)) is True
    assert approve(Approval("outlook_send_draft", "MCP_SERVER", "Send?", None)) is False


def test_a_broken_tenant_check_keeps_a_forbidden_call(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_tenant: object) -> list[str]:
        raise ConnectionError

    monkeypatch.setattr(run, "run_turn", lambda *_, **__: chat_turn("Sent", 1))
    monkeypatch.setitem(run.VERIFIERS, "broken", broken)
    entry = {
        "ask": "x",
        "chain": [{"tool": "outlook_list_mail"}],
        "must_not": ["outlook_list_mail"],
        "live": {"verify": "broken"},
    }

    verdict, _ = run.run_sample(
        CONFIG,
        Scenario("uc-04-99", "", entry, ()),
        QaUser("mia", "s"),
        ListingLoki(),
        "r1",
        lambda *_: None,
        False,
    )

    assert (verdict.hard, verdict.void) == (("must_not:outlook_list_mail",), None)


def test_a_broken_tenant_check_voids_a_clean_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_tenant: object) -> list[str]:
        raise ConnectionError

    monkeypatch.setattr(run, "run_turn", lambda *_, **__: chat_turn("Done", 1))
    monkeypatch.setitem(run.VERIFIERS, "broken", broken)
    entry = {"ask": "x", "chain": [{"tool": "outlook_list_mail"}], "live": {"verify": "broken"}}

    verdict, _ = run.run_sample(
        CONFIG,
        Scenario("uc-04-99", "", entry, ()),
        QaUser("mia", "s"),
        ListingLoki(),
        "r1",
        lambda *_: None,
        False,
    )

    assert (verdict.hard, verdict.void) == ((), "verify_error:ConnectionError")
