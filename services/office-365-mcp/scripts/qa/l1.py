"""Run the live use cases in-process with a model and the recorded fixtures, and compare two commits."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx
from fastmcp import Client, FastMCP
from fastmcp.client.elicitation import ElicitResult
from fastmcp.client.transports import FastMCPTransport
from fastmcp.exceptions import ToolError
from mcp.types import Tool

from scripts.qa.grade import (
    Call,
    Json,
    Run,
    Score,
    Turn,
    Verdict,
    gate,
    grade,
    score,
    steps_of,
    tools_of,
)
from scripts.qa.live import SERVICE, Scenario, scenarios
from tests.e2e.test_scenarios import HERE, Replay, build_server, patch_obo, resolved

type Message = dict[str, object]
type Model = Callable[[list[Message], list[Message]], Awaitable[Message]]

MAX_ROUNDS = 8
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
SYSTEM = (
    "You are an assistant that works on the Microsoft 365 data of the user with the tools given. "
    "Today is {today}. Call a tool when the task needs data or a change."
)


@dataclass
class Asker:
    declined: frozenset[str]
    current: str = ""
    asked: list[str] = field(default_factory=list)

    async def __call__(
        self, _message: str, _type: object, params: object, _context: object
    ) -> ElicitResult[dict[str, str]]:
        self.asked.append(self.current)
        if self.current in self.declined:
            return ElicitResult(action="decline")
        schema = getattr(params, "requested_schema", {}) or {}
        choices = schema.get("properties", {}).get("value", {}).get("enum", [])
        return ElicitResult(action="accept", content={"value": str(choices[0])} if choices else {})


def openai_model(base_url: str, model: str, api_key: str) -> Model:
    async def complete(messages: list[Message], tools: list[Message]) -> Message:
        async with httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=120,
            trust_env=False,
        ) as client:
            answer = await client.post(
                "/chat/completions", json={"model": model, "messages": messages, "tools": tools}
            )
        answer.raise_for_status()
        return answer.json()["choices"][0]["message"]

    return complete


def function_of(tool: Tool) -> Message:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": tool.inputSchema,
        },
    }


def _declined(entry: Json) -> frozenset[str]:
    return frozenset(
        name for step in steps_of(entry) if step.get("approval") == "no" for name in tools_of(step)
    )


@dataclass
class LenientReplay(Replay):
    misses: int = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        answer = super().__call__(request)
        if self.unmatched:
            self.misses += len(self.unmatched)
            self.unmatched.clear()
        return answer


async def _call(client: Client[FastMCPTransport], asker: Asker, name: str, raw: str) -> Call:
    try:
        arguments = json.loads(raw or "{}")
    except ValueError:
        return Call(name, {}, "the arguments are no JSON", is_error=True)
    if not isinstance(arguments, dict):
        return Call(name, {}, "the arguments are no JSON object", is_error=True)
    asker.current = name
    try:
        answer = await client.call_tool(name, arguments)
        content = answer.structured_content or [block.model_dump() for block in answer.content]
        return Call(name, arguments, json.dumps(content, default=str))
    except ToolError as error:
        return Call(name, arguments, str(error), is_error=True)


async def converse(
    server: FastMCP[None],
    scenario: Scenario,
    model: Model,
    fixture: str | None,
    model_host: str | None = None,
) -> Run:
    interactions = (
        json.loads((HERE / "fixtures" / f"{fixture}.json").read_text()) if fixture else []
    )
    replay = LenientReplay(interactions)
    asker = Asker(_declined(scenario.entry))
    messages: list[Message] = [
        {"role": "system", "content": SYSTEM.format(today=datetime.now(UTC).date())}
    ]
    turns: list[Turn] = []
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as graph:
        if model_host:
            graph.route(host=model_host).pass_through()
        graph.route().mock(side_effect=replay)
        async with Client(FastMCPTransport(server), elicitation_handler=asker, mode="legacy") as c:
            tools = [function_of(tool) for tool in await c.list_tools()]
            for ask in scenario.asks_for("l1run", "support@example.com"):
                messages.append({"role": "user", "content": ask})
                calls: list[Call] = []
                asked_before = len(asker.asked)
                text, answered = "", False
                for _ in range(MAX_ROUNDS):
                    try:
                        reply = await model(messages, tools)
                    except httpx.HTTPError, KeyError, ValueError:
                        if not calls and not any(turn.calls for turn in turns):
                            raise
                        turns.append(Turn(text, tuple(calls), (), timed_out=True))
                        return Run(tuple(turns))
                    messages.append({key: value for key, value in reply.items() if value})
                    wanted = reply.get("tool_calls") or []
                    if not isinstance(wanted, list) or not wanted:
                        text, answered = str(reply.get("content") or ""), True
                        break
                    for request in wanted:
                        function = request["function"]
                        call = await _call(c, asker, function["name"], function["arguments"])
                        calls.append(call)
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": request["id"],
                                "content": call.response or "",
                            }
                        )
                approvals = tuple(asker.asked[asked_before:])
                turns.append(Turn(text, tuple(calls), approvals, timed_out=not answered))
    return Run(tuple(turns))


def evaluate(
    model: Model, chosen: Sequence[Scenario], samples: int, model_host: str | None = None
) -> dict[str, Score]:
    server = build_server()
    totals: dict[str, Score] = {}
    with pytest.MonkeyPatch.context() as monkeypatch:
        patch_obo(monkeypatch)
        for scenario in chosen:
            fixture = scenario.entry.get("fixture")
            verdicts: list[Verdict] = []
            for _ in range(samples):
                try:
                    run = asyncio.run(
                        converse(
                            server, scenario, model, str(fixture) if fixture else None, model_host
                        )
                    )
                except (httpx.HTTPError, KeyError, ValueError) as error:
                    verdicts.append(Verdict((), False, None, None, f"error:{type(error).__name__}"))
                    continue
                verdict = grade(scenario.entry, run, resolved)
                if isinstance(scenario.live.get("judge"), str) and not verdict.hard:
                    verdict = replace(verdict, void=verdict.void or "judge")
                verdicts.append(verdict)
            totals[scenario.id] = score(verdicts)
    return totals


def _from_env() -> Model:
    missing = [
        name for name in ("L1_MODEL_URL", "L1_MODEL", "L1_API_KEY") if name not in os.environ
    ]
    if missing:
        sys.exit(f"set {', '.join(missing)}: an OpenAI-compatible endpoint, model, and key")
    url = httpx.URL(os.environ["L1_MODEL_URL"])
    if url.scheme != "https" and url.host not in _LOCAL_HOSTS:
        sys.exit("L1_MODEL_URL must use https, except for localhost")
    return openai_model(
        os.environ["L1_MODEL_URL"], os.environ["L1_MODEL"], os.environ["L1_API_KEY"]
    )


def base_scores(ref: str, argv: Sequence[str]) -> dict[str, Score]:
    root = Path(
        subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
        ).stdout.strip()
    )
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["git", "worktree", "add", "--detach", folder, ref], cwd=root, check=True)
        try:
            base_src = Path(folder) / SERVICE.relative_to(root) / "src"
            env = os.environ | {"PYTHONPATH": f"{base_src}{os.pathsep}{SERVICE}"}
            done = subprocess.run(
                [sys.executable, "-m", "scripts.qa.l1", *argv, "--json"],
                cwd=SERVICE,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", folder], cwd=root, check=True)
    if done.returncode != 0:
        sys.exit(f"the run on {ref} failed:\n{done.stderr[-2000:]}")
    return {
        key: Score(**value | {"hard": frozenset(value["hard"])})
        for key, value in json.loads(done.stdout).items()
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", default=[], metavar="ID")
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--base", help="a git ref to compare with, such as origin/main")
    parser.add_argument("--json", action="store_true", help="print the scores as JSON")
    options = parser.parse_args(argv)
    chosen = [
        s
        for s in scenarios()
        if "fixture" in s.entry and (not options.only or s.id in options.only)
    ]
    if not chosen:
        sys.exit("no live entry with a fixture matches --only")
    head = evaluate(
        _from_env(), chosen, options.samples, httpx.URL(os.environ["L1_MODEL_URL"]).host
    )
    if options.json:
        print(json.dumps({k: asdict(v) | {"hard": sorted(v.hard)} for k, v in head.items()}))
        return 0
    forwarded = [
        *(["--only", *options.only] if options.only else []),
        "--samples",
        str(options.samples),
    ]
    base = base_scores(options.base, forwarded) if options.base else {}
    failed = False
    for scenario_id, total in head.items():
        verdict = gate(total, base.get(scenario_id))
        failed |= verdict in ("fail", "void")
        print(
            f"{verdict:4}  {scenario_id}  chain {total.chain}/{total.samples}  "
            f"outcome {total.outcome}/{total.samples}  {', '.join(sorted(total.hard))}"
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
