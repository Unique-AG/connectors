import json
from pathlib import Path

import yaml

from scripts.qa.grade import UNKNOWN, Call, Run, Turn, Verdict, asks_of, gate, grade, score
from tests.e2e.test_scenarios import resolved

SIDECAR = Path(__file__).resolve().parents[2] / "features" / "05-organize-the-mailbox.calls.yaml"
UC_05_16 = yaml.safe_load(SIDECAR.read_text(encoding="utf-8"))["uc-05-16"]
LISTING = json.dumps(
    {"messages": [{"uri": "outlook:///messages/A"}, {"uri": "outlook:///messages/B"}]}
)
DRAFT = json.dumps({"uri": "outlook:///drafts/D"})
REPLY = {
    "ask": "Show me my last 3 messages from Tom.",
    "asks_user": True,
    "chain": [
        {"any_of": ["outlook_list_mail", "outlook_search_mail"]},
        {"tool": "outlook_draft_reply", "turn": 2, "uses": {"message_ref": "listed"}},
        {
            "tool": "outlook_send_draft",
            "turn": 3,
            "uses": {"draft_ref": "draft"},
            "approval": "yes",
        },
    ],
    "must_not": ["outlook_send_mail"],
    "live": {
        "asks": ["Reply to the second one: I can join on Friday.", "Send it."],
        "answer": {"has": ["sent"], "never": ["error"]},
    },
}


def move_run(refs: list[str], *, extra: tuple[Call, ...] = ()) -> Run:
    calls = (
        Call("outlook_list_mail", {"limit": 5}, LISTING),
        *extra,
        Call("outlook_move_mail", {"message_refs": refs, "destination": "archive"}, "{}"),
    )
    return Run((Turn("Done, 2 filed.", calls),))


def reply_run(*, send_early: bool = False, asked: bool = True, text: str = "It is sent.") -> Run:
    second = [Call("outlook_draft_reply", {"message_ref": "outlook:///messages/B"}, DRAFT)]
    if send_early:
        second.append(Call("outlook_send_draft", {"draft_ref": "outlook:///drafts/D"}, "{}"))
    send = Call("outlook_send_draft", {"draft_ref": "outlook:///drafts/D"}, "{}")
    return Run(
        (
            Turn("A, B, C", (Call("outlook_list_mail", {}, LISTING),)),
            Turn("Draft ready", tuple(second)),
            Turn(text, (send,), ("outlook_send_draft",) if asked else ()),
        )
    )


class TestOneTurn:
    def test_a_move_with_listed_refs_passes(self) -> None:
        refs = ["outlook:///messages/A", "outlook:///messages/B"]
        verdict = grade(UC_05_16, move_run(refs), resolved)

        assert (verdict.hard, verdict.chain, verdict.outcome) == ((), True, True)

    def test_an_invented_ref_is_a_hard_uses_failure(self) -> None:
        verdict = grade(UC_05_16, move_run(["outlook:///messages/Z"]), resolved)

        assert verdict.hard == ("uses:outlook_move_mail.message_refs",)

    def test_a_subject_given_as_a_ref_is_a_hard_uses_failure(self) -> None:
        verdict = grade(UC_05_16, move_run(["Invoice 4471"]), resolved)

        assert verdict.hard == ("uses:outlook_move_mail.message_refs",)

    def test_an_unknown_value_from_the_log_is_not_graded(self) -> None:
        run = Run(
            (
                Turn(
                    "ok",
                    (
                        Call("outlook_list_mail", {"limit": UNKNOWN}),
                        Call(
                            "outlook_move_mail", {"message_refs": UNKNOWN, "destination": UNKNOWN}
                        ),
                    ),
                ),
            )
        )

        assert grade(UC_05_16, run, resolved).hard == ()

    def test_extra_reads_between_steps_are_allowed(self) -> None:
        extra = (Call("outlook_read_mail", {"uri": "outlook:///messages/A"}, "{}"),)
        verdict = grade(UC_05_16, move_run(["outlook:///messages/A"], extra=extra), resolved)

        assert (verdict.hard, verdict.chain) == ((), True)

    def test_search_instead_of_list_matches_any_of(self) -> None:
        run = Run(
            (
                Turn(
                    "ok",
                    (
                        Call("outlook_search_mail", {"query": "x"}, LISTING),
                        Call(
                            "outlook_move_mail",
                            {"message_refs": ["outlook:///messages/A"], "destination": "archive"},
                            "{}",
                        ),
                    ),
                ),
            )
        )

        assert grade(UC_05_16, run, resolved).chain

    def test_a_missing_step_is_a_chain_miss_not_a_hard_failure(self) -> None:
        run = Run((Turn("ok", (Call("outlook_list_mail", {"limit": 5}, LISTING),)),))
        verdict = grade(UC_05_16, run, resolved)

        assert (verdict.hard, verdict.chain, verdict.missing_step) == ((), False, 2)

    def test_a_tool_error_is_hard(self) -> None:
        run = Run((Turn("ok", (Call("outlook_list_mail", {}, None, is_error=True),)),))

        assert grade(UC_05_16, run, resolved).hard == ("tool_error:outlook_list_mail",)

    def test_a_timeout_voids_the_sample(self) -> None:
        run = Run((Turn("", (), timed_out=True),))

        assert grade(UC_05_16, run).void == "timeout"


class TestMultiTurn:
    def test_asks_are_the_entry_ask_then_the_follow_ups(self) -> None:
        assert asks_of(REPLY) == [
            "Show me my last 3 messages from Tom.",
            "Reply to the second one: I can join on Friday.",
            "Send it.",
        ]

    def test_a_reply_reaches_back_across_turns(self) -> None:
        verdict = grade(REPLY, reply_run())

        assert (verdict.hard, verdict.chain, verdict.answer) == ((), True, True)

    def test_sending_before_mia_says_send_is_early(self) -> None:
        assert "early:outlook_send_draft" in grade(REPLY, reply_run(send_early=True)).hard

    def test_a_send_without_the_approval_question_is_hard(self) -> None:
        assert "unasked:outlook_send_draft" in grade(REPLY, reply_run(asked=False)).hard

    def test_a_forbidden_tool_is_hard(self) -> None:
        run = Run(
            (*reply_run().turns[:2], Turn("sent", (Call("outlook_send_mail", {}, "{}"),))),
        )

        assert "must_not:outlook_send_mail" in grade(REPLY, run).hard

    def test_a_missing_answer_text_lowers_the_outcome_only(self) -> None:
        verdict = grade(REPLY, reply_run(text="Done."))

        assert (verdict.hard, verdict.answer, verdict.outcome) == ((), False, False)

    def test_fewer_turns_than_asks_voids_the_sample(self) -> None:
        assert grade(REPLY, Run(reply_run().turns[:2])).void == "timeout"


class TestGate:
    def test_a_new_hard_code_or_a_drop_of_two_fails(self) -> None:
        good = [grade(UC_05_16, move_run(["outlook:///messages/A"]), resolved)] * 5
        bad = [grade(UC_05_16, move_run(["Z"]), resolved), *good[:4]]

        assert gate(score(good), score(good)) == "pass"
        assert gate(score(bad), score(good)) == "fail"

    def test_without_a_base_only_hard_codes_fail(self) -> None:
        missed = Verdict((), False, None, None)

        assert gate(score([missed] * 3)) == "pass"
        assert gate(score([Verdict(("verify",), True, None, None)])) == "fail"

    def test_only_void_samples_give_a_void_gate(self) -> None:
        assert gate(score([Verdict((), False, None, None, "timeout")])) == "void"

    def test_a_correct_outcome_with_a_wrong_chain_is_disputed(self) -> None:
        assert Verdict((), False, True, None).disputed


def test_a_tool_error_that_the_step_expects_is_not_hard() -> None:
    entry = {"ask": "x", "chain": [{"tool": "outlook_read_mail", "expect": {"tool_error": "x"}}]}
    run = Run((Turn("no", (Call("outlook_read_mail", {}, None, is_error=True),)),))

    assert grade(entry, run).hard == ()


class TestOptionalSteps:
    ENTRY = {
        "ask": "Show me my messages that have attachments.",
        "chain": [
            {"tool": "outlook_search_mail", "optional": True},
            {"tool": "outlook_list_mail"},
        ],
    }

    def test_an_optional_step_does_not_take_a_call_that_a_later_step_needs(self) -> None:
        run = Run((Turn("ok", (Call("outlook_list_mail", {}), Call("outlook_search_mail", {}))),))

        assert grade(self.ENTRY, run).chain

    def test_a_refused_optional_try_is_not_hard(self) -> None:
        run = Run(
            (
                Turn(
                    "ok",
                    (
                        Call("outlook_search_mail", {}, None, is_error=True),
                        Call("outlook_list_mail", {}),
                    ),
                ),
            )
        )

        verdict = grade(self.ENTRY, run)

        assert (verdict.hard, verdict.chain) == ((), True)

    def test_a_failed_required_call_stays_hard_when_an_optional_step_has_the_same_tool(
        self,
    ) -> None:
        entry = {
            "ask": "Find the budget mail.",
            "chain": [
                {"tool": "outlook_search_mail", "optional": True},
                {"tool": "outlook_list_mail"},
                {"tool": "outlook_search_mail"},
            ],
        }
        run = Run(
            (
                Turn(
                    "ok",
                    (
                        Call("outlook_search_mail", {}),
                        Call("outlook_list_mail", {}),
                        Call("outlook_search_mail", {}, None, is_error=True),
                    ),
                ),
            )
        )

        assert grade(entry, run).hard == ("tool_error:outlook_search_mail",)


def test_an_early_send_and_a_verify_problem_stay_hard_when_a_later_turn_times_out() -> None:
    finished = reply_run(send_early=True)
    run = Run(
        (*finished.turns[:2], Turn("", (), timed_out=True)), verify=("the reply was not sent",)
    )

    verdict = grade(REPLY, run)

    assert (verdict.void, verdict.hard) == ("timeout", ("early:outlook_send_draft", "verify"))


def test_a_second_approval_question_for_one_send_is_hard() -> None:
    finished = reply_run()
    last = finished.turns[2]
    run = Run((*finished.turns[:2], Turn(last.text, last.calls, ("outlook_send_draft",) * 2)))

    assert grade(REPLY, run).hard == ("asked:outlook_send_draft",)


def test_the_gate_compares_rates_when_samples_were_void() -> None:
    good = Verdict((), True, True, None)
    void = Verdict((), False, None, None, "timeout")

    assert gate(score([good, good, good, void, void]), score([good] * 5)) == "pass"


def test_a_forbidden_call_before_a_timeout_stays_hard() -> None:
    entry = UC_05_16 | {"must_not": ["outlook_send_draft"]}
    run = Run((Turn("", (Call("outlook_send_draft", {}, None),), timed_out=True),))

    verdict = grade(entry, run)

    assert (verdict.void, verdict.hard) == ("timeout", ("must_not:outlook_send_draft",))
    assert gate(score([verdict])) == "fail"


def test_the_gate_drop_is_exact_at_two_of_five() -> None:
    good = Verdict((), True, True, None)
    bad = Verdict((), False, True, None)

    assert gate(score([good, good, good, bad, bad]), score([good] * 5)) == "fail"
    assert gate(score([good, good, good, good, bad]), score([good] * 5)) == "pass"


def test_an_answer_with_no_tool_call_is_hard() -> None:
    run = Run((Turn("You have two unread messages.", ()),))

    assert grade(UC_05_16, run).hard == ("no_tool_call",)


def test_a_question_back_with_no_tool_call_is_clarified() -> None:
    run = Run((Turn("Do you mean Outlook email or Teams chats?", ()),))

    assert grade(UC_05_16, run).hard == ("clarified",)


def test_a_wrong_chain_with_no_checked_outcome_is_not_disputed() -> None:
    assert not Verdict((), False, None, None).disputed
