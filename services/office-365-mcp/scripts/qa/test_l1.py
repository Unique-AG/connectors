import json
from collections.abc import Mapping
from pathlib import Path

import yaml

from scripts.qa.grade import gate, steps_of
from scripts.qa.l1 import Message, Model, evaluate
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


def test_a_model_that_sends_instead_breaks_the_gate() -> None:
    entry = UC_02_01 | {"live": {}, "must_not": ["outlook_send_draft"]}
    scenario = Scenario("uc-02-01", "", entry, ())
    good = evaluate(scripted(UC_02_01, "ok"), [scenario], 1)["uc-02-01"]

    bad = evaluate(scripted(UC_02_01, "ok", tool="outlook_send_draft"), [scenario], 1)["uc-02-01"]

    assert "must_not:outlook_send_draft" in bad.hard
    assert gate(bad, good) == "fail"
