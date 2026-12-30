import asyncio
import json
from collections.abc import Mapping
from pathlib import Path

import httpx
import pytest
import yaml

from scripts.qa.grade import gate, steps_of
from scripts.qa.l1 import Asker, Message, Model, _call, evaluate, main
from scripts.qa.live import Scenario
from tests.e2e.test_scenarios import resolved

SIDECAR = Path(__file__).resolve().parents[2] / "features" / "02-find-and-read-mail.calls.yaml"
UC_02_01 = yaml.safe_load(SIDECAR.read_text(encoding="utf-8"))["uc-02-01"]


def scripted(entry: Mapping[str, object], answer: str, tool: str | None = None) -> Model:
    async def model(messages: list[Message], tools: list[Message]) -> Message:
        assert {"outlook_list_mail", "outlook_send_draft"} <= {
            str(tool["function"]["name"]) for tool in tools
        }
        done = [message for message in messages if message["role"] == "tool"]
        steps = steps_of(entry)
        if len(done) >= len(steps):
            return {"role": "assistant", "content": answer}
        step = steps[len(done)]
        results = [json.loads(str(message["content"])) for message in done]
        given = {**dict(step.get("args", {})), **dict(step.get("bind", {}))}
        call = {
            "id": f"call-{len(done)}",
            "type": "function",
            "function": {
                "name": tool or step["tool"],
                "arguments": json.dumps({k: resolved(v, results) for k, v in given.items()}),
            },
        }
        return {"role": "assistant", "content": None, "tool_calls": [call]}

    return model


def test_a_model_that_follows_the_sidecar_passes() -> None:
    scenario = Scenario("uc-02-01", "", UC_02_01 | {"live": {}}, ())

    total = evaluate(scripted(UC_02_01, "Invoice 4471 and Lunch on Friday?"), [scenario], 1)[
        "uc-02-01"
    ]

    assert (total.samples, total.hard, total.chain, total.outcome) == (1, frozenset(), 1, 1)


def test_a_model_error_voids_only_its_sample() -> None:
    async def failing(_messages: list[Message], _tools: list[Message]) -> Message:
        raise httpx.HTTPStatusError(
            "429", request=httpx.Request("POST", "https://model"), response=httpx.Response(429)
        )

    scenario = Scenario("uc-02-01", "", UC_02_01 | {"live": {}}, ())

    total = evaluate(failing, [scenario], 2)["uc-02-01"]

    assert (total.samples, total.void, gate(total)) == (0, 2, "void")


def test_a_forbidden_call_before_a_model_error_is_graded() -> None:
    async def send_then_fail(messages: list[Message], _tools: list[Message]) -> Message:
        if any(message["role"] == "tool" for message in messages):
            raise httpx.HTTPStatusError(
                "429", request=httpx.Request("POST", "https://model"), response=httpx.Response(429)
            )
        call = {
            "id": "call-0",
            "type": "function",
            "function": {"name": "outlook_list_mail", "arguments": "{}"},
        }
        return {"role": "assistant", "content": None, "tool_calls": [call]}

    entry = UC_02_01 | {"live": {}, "must_not": ["outlook_list_mail"]}

    total = evaluate(send_then_fail, [Scenario("uc-02-01", "", entry, ())], 1)["uc-02-01"]

    assert "must_not:outlook_list_mail" in total.hard


def test_a_sample_that_needs_a_judge_is_void_in_l1() -> None:
    entry = UC_02_01 | {"live": {"judge": "Is it right?"}}

    total = evaluate(scripted(UC_02_01, "ok"), [Scenario("uc-02-01", "", entry, ())], 1)["uc-02-01"]

    assert (total.samples, total.void, total.hard) == (0, 1, frozenset())


def test_a_model_that_never_stops_calling_tools_times_out() -> None:
    async def looping(messages: list[Message], _tools: list[Message]) -> Message:
        call = {
            "id": f"call-{len(messages)}",
            "type": "function",
            "function": {"name": "outlook_list_mail", "arguments": "{}"},
        }
        return {"role": "assistant", "content": None, "tool_calls": [call]}

    scenario = Scenario("uc-02-01", "", UC_02_01 | {"live": {}}, ())

    total = evaluate(looping, [scenario], 1)["uc-02-01"]

    assert (total.samples, total.void) == (0, 1)


def test_a_model_that_sends_instead_breaks_the_gate() -> None:
    entry = UC_02_01 | {"live": {}, "must_not": ["outlook_send_draft"]}
    scenario = Scenario("uc-02-01", "", entry, ())
    good = evaluate(scripted(UC_02_01, "ok"), [scenario], 1)["uc-02-01"]

    bad = evaluate(scripted(UC_02_01, "ok", tool="outlook_send_draft"), [scenario], 1)["uc-02-01"]

    assert "must_not:outlook_send_draft" in bad.hard
    assert gate(bad, good) == "fail"


def test_l1_refuses_a_plain_http_model_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("L1_MODEL_URL", "http://models.example.test/v1")
    monkeypatch.setenv("L1_MODEL", "m")
    monkeypatch.setenv("L1_API_KEY", "k")

    with pytest.raises(SystemExit, match="https"):
        main([])


def test_l1_stops_when_no_entry_is_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("L1_MODEL_URL", "http://localhost:1/v1")
    monkeypatch.setenv("L1_MODEL", "m")
    monkeypatch.setenv("L1_API_KEY", "k")

    with pytest.raises(SystemExit, match="no live entry"):
        main(["--only", "uc-00-00"])


def test_arguments_that_are_no_object_are_a_tool_error() -> None:
    call = asyncio.run(_call(None, Asker(frozenset()), "outlook_list_mail", "[1]"))  # pyright: ignore[reportArgumentType]

    assert (call.is_error, call.response) == (True, "the arguments are no JSON object")
