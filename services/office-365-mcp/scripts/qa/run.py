"""Run the office-365-mcp QA playbook against the Unique QA chat. See scripts/qa/README.md."""

import argparse
import json
import os
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import unique_sdk

from scripts.qa import graph
from scripts.qa.chat import Identity, Turn, run_turn
from scripts.qa.scenarios import SCENARIOS, People, Scenario

ENV_FILES = (Path("~/.config/dogfood/env"), Path("~/.config/dogfood/qa.env"))
REPORT_ROOT = Path("~/.cache/office-365-mcp-qa").expanduser()
DEFAULT_API_BASE = "https://gateway.qa.unique.app/public/chat-gen2"
NEEDS_HUMAN = 2


@dataclass(frozen=True)
class Config:
    company_id: str
    space_id: str
    assistant_id: str
    server_name: str
    users: Mapping[str, str]
    people: People


@dataclass(frozen=True)
class Readiness:
    persona: str
    connected: bool
    sign_in_url: str | None
    enabled_tools: frozenset[str]
    graph_ready: bool
    problems: tuple[str, ...]


@dataclass(frozen=True)
class Outcome:
    scenario: str
    covers: str
    result: str
    problems: tuple[str, ...]
    chat_id: str | None = None
    turn: Turn | None = None


def read_env(paths: Sequence[Path]) -> dict[str, str]:
    values: dict[str, str] = {}
    for path in paths:
        expanded = path.expanduser()
        if not expanded.is_file():
            continue
        for line in expanded.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.removeprefix("export ").partition("=")
            if sep and key.strip() and not key.lstrip().startswith("#"):
                values[key.strip()] = value.strip().strip("'\"")
    return {
        **values,
        **{k: v for k, v in os.environ.items() if k in values or k.startswith(("UNIQUE_", "QA_"))},
    }


def configure(env: Mapping[str, str]) -> Config:
    missing = [
        name
        for name in (
            "UNIQUE_API_KEY",
            "UNIQUE_APP_ID",
            "UNIQUE_COMPANY_ID",
            "UNIQUE_SPACE_ID",
            "UNIQUE_ASSISTANT_ID",
            "QA_USER_MIA",
            "QA_USER_TOM",
            "SEED_UPNS",
            "SEED_SHARED_UPN",
        )
        if not env.get(name)
    ]
    if missing:
        sys.exit(f"Set {', '.join(missing)} in ~/.config/dogfood/qa.env or ~/.config/dogfood/env.")
    unique_sdk.api_key = env["UNIQUE_API_KEY"]
    unique_sdk.app_id = env["UNIQUE_APP_ID"]
    unique_sdk.api_base = env.get("UNIQUE_API_BASE", DEFAULT_API_BASE)
    mia, anna, tom = (upn.strip() for upn in env["SEED_UPNS"].split(","))
    return Config(
        company_id=env["UNIQUE_COMPANY_ID"],
        space_id=env["UNIQUE_SPACE_ID"],
        assistant_id=env["UNIQUE_ASSISTANT_ID"],
        server_name=env.get("QA_MCP_SERVER_NAME", "office"),
        users={"mia": env["QA_USER_MIA"], "tom": env["QA_USER_TOM"]},
        people=People(
            mia=mia,
            anna=anna,
            tom=tom,
            shared=env["SEED_SHARED_UPN"],
            admin=env.get("QA_DELEGATE_OWNER", f"admin@{mia.split('@')[1]}"),
            run=time.strftime("%m%d-%H%M%S"),
        ),
    )


def upn_of(config: Config, persona: str) -> str:
    return getattr(config.people, persona)


def readiness(config: Config, persona: str) -> Readiness:
    status = unique_sdk.Space.get_mcp_server_status(
        config.users[persona], config.company_id, config.space_id
    )
    servers = [
        s for s in status.get("mcpServers", []) if config.server_name.lower() in s["name"].lower()
    ]
    problems: list[str] = []
    if len(servers) != 1:
        names = [s["name"] for s in status.get("mcpServers", [])]
        problems.append(
            f"expected one MCP server matching {config.server_name!r} on the space, found {names}"
        )
    server = servers[0] if len(servers) == 1 else None
    connected = bool(server and server["isOAuth2Connected"])
    if server and not server["isEnabled"]:
        problems.append(f"{server['name']} is not enabled on the space")
    if server and not connected:
        problems.append(f"{persona} has not connected {server['name']}: open the sign-in link once")
    try:
        graph.client_for(upn_of(config, persona)).close()
        graph_ready = True
    except graph.SignInNeeded as reason:
        graph_ready = False
        problems.append(str(reason))
    return Readiness(
        persona=persona,
        connected=connected,
        sign_in_url=server.get("oauth2Url") if server and not connected else None,
        enabled_tools=frozenset(server["enabledToolNames"]) if server else frozenset(),
        graph_ready=graph_ready,
        problems=tuple(problems),
    )


def run_scenario(config: Config, scenario: Scenario, ready: Readiness, keep: bool) -> Outcome:
    absent = sorted(scenario.tools - ready.enabled_tools)
    if absent:
        return Outcome(
            scenario.id, scenario.covers, "SKIP", (f"not enabled for the space: {absent}",)
        )
    who = Identity(config.users[scenario.persona], config.company_id)
    people = config.people
    client = graph.client_for(upn_of(config, scenario.persona))
    state: dict[str, Any] = {}
    try:
        if scenario.setup:
            state = scenario.setup(client, people)
        turn = run_turn(
            who,
            assistant_id=config.assistant_id,
            title=f"QA {people.run} {scenario.id}",
            prompt=scenario.prompt(people, state),
            known_tools=ready.enabled_tools,
        )
        problems = [problem for check in scenario.checks for problem in check(turn, people)]
        if turn.tool_call_source == "none":
            problems.append(
                "no tool calls readable: enable tool call persistence or grant chat.debug.read"
            )
        if scenario.verify:
            problems.extend(scenario.verify(client, people, state))
        return Outcome(
            scenario.id,
            scenario.covers,
            "FAIL" if problems else "PASS",
            tuple(problems),
            turn.chat_id,
            turn,
        )
    except Exception as error:  # noqa: BLE001 - one broken scenario must not stop the others
        return Outcome(scenario.id, scenario.covers, "ERROR", (f"{type(error).__name__}: {error}",))
    finally:
        if scenario.cleanup and not keep:
            try:
                scenario.cleanup(client, people, state)
            except Exception as error:  # noqa: BLE001
                print(f"cleanup of {scenario.id} failed: {error}", file=sys.stderr)
        client.close()


def print_readiness(results: Sequence[Readiness]) -> None:
    for ready in results:
        state = "ready" if not ready.problems else "needs-human"
        print(
            f"{ready.persona:5} {state:12} connected={ready.connected} graph={ready.graph_ready} "
            f"tools={len(ready.enabled_tools)}"
        )
        for problem in ready.problems:
            print(f"      - {problem}")
        if ready.sign_in_url:
            print(f"      sign-in: {ready.sign_in_url}")


def write_report(config: Config, outcomes: Sequence[Outcome]) -> Path:
    folder = REPORT_ROOT / config.people.run
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / "report.json"
    path.write_text(
        json.dumps([asdict(o) for o in outcomes], indent=2, default=str), encoding="utf-8"
    )
    path.chmod(0o600)
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "list", "run"])
    parser.add_argument("--only", nargs="+", default=[], metavar="SCENARIO")
    parser.add_argument("--read-only", action="store_true", help="skip the scenarios that write")
    parser.add_argument("--keep", action="store_true", help="do not delete what the scenarios made")
    arguments = parser.parse_args(argv)

    chosen = [
        s
        for s in SCENARIOS
        if (not arguments.only or s.id in arguments.only) and not (arguments.read_only and s.writes)
    ]
    if arguments.command == "list":
        for scenario in chosen:
            print(
                f"{scenario.id:28} {scenario.persona:5} {'write' if scenario.writes else 'read':6} {scenario.covers}"
            )
        return 0

    config = configure(read_env(ENV_FILES))
    personas = sorted({s.persona for s in chosen})
    ready = {persona: readiness(config, persona) for persona in personas}
    print_readiness(list(ready.values()))
    if arguments.command == "check":
        return NEEDS_HUMAN if any(r.problems for r in ready.values()) else 0

    outcomes = []
    for scenario in chosen:
        if ready[scenario.persona].problems:
            outcome = Outcome(
                scenario.id, scenario.covers, "SKIP", (f"{scenario.persona} is not ready",)
            )
        else:
            outcome = run_scenario(config, scenario, ready[scenario.persona], arguments.keep)
        outcomes.append(outcome)
        print(f"{outcome.result:5} {scenario.id}  chat={outcome.chat_id or '-'}")
        for problem in outcome.problems:
            print(f"      - {problem}")
    print(f"report: {write_report(config, outcomes)}")
    return 1 if any(o.result in {"FAIL", "ERROR"} for o in outcomes) else 0


if __name__ == "__main__":
    sys.exit(main())
