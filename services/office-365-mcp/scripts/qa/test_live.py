from pathlib import Path

from scripts.qa.live import DEFAULT_PERSONA, DEFAULT_SAMPLES, Scenario, read_only_tools, scenarios

FEATURE = """\
Feature: Mail

  @uc-09-01
  Scenario: Mia reads her unread mail
    Given Mia has unread mail
    When Mia asks "Which messages are unread?"
    Then the assistant lists them
    And it reads no message body

  @uc-09-02
  Scenario: Mia files a message
    When Mia asks "File it"
    Then it is filed
"""
SIDECAR = """\
uc-09-01:
  ask: "Which messages are unread?"
  asks_user: false
  chain:
    - tool: outlook_list_mail
  live:
    asks: ["Open the second one. Ref {run}."]
    answer: {has: ["Laptop"]}
uc-09-02:
  ask: "File it"
  asks_user: true
  chain:
    - tool: outlook_move_mail
  live: {persona: tom, samples: 1}
uc-09-03:
  ask: "Not live"
  asks_user: false
  chain: [{tool: outlook_list_mail}]
"""


def write_features(folder: Path) -> Path:
    (folder / "09-mail.feature").write_text(FEATURE, encoding="utf-8")
    (folder / "09-mail.calls.yaml").write_text(SIDECAR, encoding="utf-8")
    return folder


def test_only_entries_with_live_are_scenarios(tmp_path: Path) -> None:
    found = list(scenarios(write_features(tmp_path)))

    assert [scenario.id for scenario in found] == ["uc-09-01", "uc-09-02"]


def test_a_scenario_carries_its_title_and_then_lines(tmp_path: Path) -> None:
    first = next(scenarios(write_features(tmp_path)))

    assert first.title == "Mia reads her unread mail"
    assert first.then == ("Then the assistant lists them", "And it reads no message body")


def test_defaults_and_overrides(tmp_path: Path) -> None:
    first, second = scenarios(write_features(tmp_path))

    assert (first.persona, first.samples) == (DEFAULT_PERSONA, DEFAULT_SAMPLES)
    assert (second.persona, second.samples) == ("tom", 1)


def test_the_run_id_goes_into_each_ask(tmp_path: Path) -> None:
    first = next(scenarios(write_features(tmp_path)))

    assert first.asks_for("r42") == ["Which messages are unread?", "Open the second one. Ref r42."]


def test_a_scenario_writes_when_one_tool_is_not_read_only(tmp_path: Path) -> None:
    first, second = scenarios(write_features(tmp_path))

    assert (first.writes, second.writes) == (False, True)


def test_read_only_tools_come_from_the_tool_annotations() -> None:
    tools = read_only_tools()

    assert {"outlook_list_mail", "outlook_read_mail"} <= tools
    assert "outlook_send_draft" not in tools


def test_a_live_ask_replaces_the_entry_ask_and_takes_the_shared_mailbox() -> None:
    entry = {"ask": "Show support@example.com", "live": {"ask": "Show {shared}. Ref {run}."}}
    scenario = Scenario("uc-02-98", "", entry, ())

    assert scenario.needs_shared
    assert scenario.asks_for("r1", "help@dogfood.test") == ["Show help@dogfood.test. Ref r1."]
