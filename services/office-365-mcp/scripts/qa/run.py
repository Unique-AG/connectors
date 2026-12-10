"""Send the live use cases to the Unique QA chat as a dogfood tester and grade them. See README.md."""

import argparse
import hashlib
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import unique_sdk

from office_365_mcp.tools import TOOL_NAMES
from scripts.qa import graph
from scripts.qa.calls import DEFAULT_LOKI, LoggedCall, Loki
from scripts.qa.chat import Approval, Identity, bare_tool_name, run_turn
from scripts.qa.chat import Turn as ChatTurn
from scripts.qa.grade import Run, Score, Turn, Verdict, gate, grade, score, steps_of, tools_of
from scripts.qa.judge import Judge, command_judge
from scripts.qa.live import Scenario, read_only_tools, scenarios
from scripts.qa.state import VERIFIERS, Tenant

ENV_FILES = (Path("~/.config/dogfood/env"), Path("~/.config/dogfood/qa.env"))
CACHE = Path("~/.cache/office-365-mcp-qa").expanduser()
DEFAULT_API_BASE = "https://gateway.qa.unique.app/public/chat"
DEFAULT_ASSISTANT = "assistant_vtphtuhdsbink14qt0qmirev"
PERSONAS = ("mia", "anna", "tom")
PASS, FAIL, NEEDS_HUMAN, PLATFORM = 0, 1, 2, 3
OTHER = "other"
CANARY = (
    "What is the subject of the newest message in my Sent Items folder? "
    "Reply with the subject only."
)
_WINDOW_NS = 2_000_000_000
_PLATFORM_ERRORS = ("The model provider rejected the request",)
_MIN_SUBJECT = 8
NOT_A_TESTER = (
    "the Office 365 connection of the QA user is signed in as none of the testers. "
    "Connect it as Mia on the QA space, then run `run.sh forget`. "
    "Or add --any-account to grade only the tool choice of the read-only scenarios."
)


@dataclass(frozen=True)
class Config:
    user_id: str
    company_id: str
    assistant_id: str
    people: Mapping[str, str]
    loki_url: str
    shared: str = ""


@dataclass(frozen=True)
class QaUser:
    persona: str
    subject: str


@dataclass
class Result:
    scenario: str
    persona: str
    status: str
    reasons: list[str] = field(default_factory=list)
    gate: str = "void"
    score: dict[str, object] = field(default_factory=dict)
    samples: list[dict[str, object]] = field(default_factory=list)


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
    return values | {
        key: value
        for key, value in os.environ.items()
        if key in values or key.startswith(("UNIQUE_", "QA_", "SEED_"))
    }


def configure(env: Mapping[str, str]) -> Config | list[str]:
    needed = ("UNIQUE_API_KEY", "UNIQUE_APP_ID", "UNIQUE_USER_ID", "UNIQUE_COMPANY_ID", "SEED_UPNS")
    missing = [name for name in needed if not env.get(name)]
    if missing:
        return [f"set {name}: run through scripts/qa/run.sh" for name in missing]
    upns = [upn.strip() for upn in env["SEED_UPNS"].split(",")]
    if len(upns) != len(PERSONAS):
        return ["SEED_UPNS must list the three testers: mia, anna, tom"]
    unique_sdk.api_key = env["UNIQUE_API_KEY"]
    unique_sdk.app_id = env["UNIQUE_APP_ID"]
    unique_sdk.api_base = env.get("UNIQUE_API_BASE", DEFAULT_API_BASE)
    return Config(
        user_id=env["UNIQUE_USER_ID"],
        company_id=env["UNIQUE_COMPANY_ID"],
        assistant_id=env.get("UNIQUE_ASSISTANT_ID", DEFAULT_ASSISTANT),
        people=dict(zip(PERSONAS, upns, strict=True)),
        loki_url=env.get("QA_LOKI_URL", DEFAULT_LOKI),
        shared=env.get("SEED_SHARED_UPN", "").strip(),
    )


def run_id() -> str:
    return time.strftime("qa%m%d%H%M%S").lower()


def _identity_file(config: Config) -> Path:
    scope = "\n".join((config.user_id, config.company_id, config.assistant_id))
    key = hashlib.sha256(scope.encode()).hexdigest()[:16]
    return CACHE / f"identity-{key}.json"


def known_identity(config: Config) -> QaUser | None:
    path = _identity_file(config)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return QaUser(str(data["persona"]), str(data["subject"]))


def _save_identity(config: Config, identity: QaUser) -> None:
    CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = _identity_file(config)
    path.write_text(json.dumps(asdict(identity)), encoding="utf-8")
    path.chmod(0o600)


def persona_of(answer: str, sent: Mapping[str, Sequence[str]]) -> str:
    quoted = answer.strip().strip("\"'").casefold()
    texts = {quoted, quoted.rstrip(".")}
    matches = [
        persona
        for persona, subjects in sent.items()
        if any(_names(subject.casefold(), text) for subject in subjects for text in texts)
    ]
    return matches[0] if len(matches) == 1 else OTHER


def _names(subject: str, text: str) -> bool:
    return subject == text or (len(subject) >= _MIN_SUBJECT and subject in text)


def learn_identity(config: Config, loki: Loki) -> QaUser | list[str]:
    sent: dict[str, list[str]] = {}
    for persona, upn in config.people.items():
        with graph.client_for(upn) as client:
            sent[persona] = graph.recent_sent_subjects(client)
    who = Identity(config.user_id, config.company_id)
    turn = run_turn(
        who,
        assistant_id=config.assistant_id,
        title=f"QA {run_id()} canary",
        prompt=CANARY,
        known_tools=frozenset(TOOL_NAMES),
        approve=lambda approval: approval.tool in read_only_tools(),
    )
    persona = persona_of(turn.text, sent)
    calls = loki.settled_calls(turn.started_ns - _WINDOW_NS, turn.ended_ns + _WINDOW_NS)
    subjects = {call.subject for call in calls}
    problems = []
    if turn.timed_out or not turn.text.strip():
        problems.append("the canary got no answer: run check again")
    if len(subjects) != 1:
        problems.append(f"the canary window holds {len(subjects)} log subjects, not 1: run again")
    if problems:
        return problems
    identity = QaUser(persona, subjects.pop())
    _save_identity(config, identity)
    return identity


def readiness(config: Config, loki: Loki) -> tuple[QaUser | None, list[str]]:
    problems: list[str] = []
    for persona, upn in config.people.items():
        try:
            graph.client_for(upn).close()
        except graph.SignInNeeded:
            problems.append(f"{persona}: no Graph sign-in, run scripts/dogfood/record_all.sh login")
    try:
        loki.calls(time.time_ns() - 60_000_000_000, time.time_ns())
    except Exception as error:  # noqa: BLE001 - any failure here means the log is not readable
        problems.append(f"QA Loki is not readable ({type(error).__name__}): run tailscale up")
    if problems:
        return None, problems
    identity = known_identity(config)
    if identity is None:
        learned = learn_identity(config, loki)
        if isinstance(learned, list):
            return None, learned
        identity = learned
    return identity, []


def offered_tools(config: Config) -> frozenset[str]:
    status = unique_sdk.Space.get_mcp_server_status(
        config.user_id, config.company_id, config.assistant_id
    )
    return frozenset(
        bare_tool_name(name, frozenset(TOOL_NAMES))
        for server in status["mcpServers"]
        if server["isEnabled"]
        for name in server["enabledToolNames"]
    )


def platform_error(texts: Sequence[str]) -> str | None:
    return "platform_error" if any(text.startswith(_PLATFORM_ERRORS) for text in texts) else None


def not_offered(entry: Mapping[str, object], offered: frozenset[str]) -> list[str]:
    return sorted(
        name
        for step in steps_of(entry)
        if not step.get("optional") and not tools_of(step) & offered
        for name in tools_of(step)
    )


def approver(scenario: Scenario) -> Callable[[Approval], bool]:
    declined = {
        name
        for step in steps_of(scenario.entry)
        if step.get("approval") == "no"
        for name in tools_of(step)
    } | {str(name) for name in scenario.entry.get("must_not") or []}
    allowed = None if scenario.writes else read_only_tools()
    return lambda approval: (
        approval.tool not in declined and (allowed is None or approval.tool in allowed)
    )


def graded_turns(
    chat_turns: Sequence[ChatTurn], calls: Sequence[LoggedCall], subject: str
) -> tuple[Turn, ...]:
    mine = [call for call in calls if call.subject == subject]
    turns = []
    for number, chat_turn in enumerate(chat_turns):
        end = chat_turn.ended_ns + _WINDOW_NS
        if number + 1 < len(chat_turns):
            end = min(end, chat_turns[number + 1].started_ns)
        inside = [call.as_call() for call in mine if chat_turn.started_ns <= call.at_ns < end]
        asked = tuple(a.tool for a in chat_turn.approvals if a.source != "INTERNAL_TOOL")
        turns.append(Turn(chat_turn.text, tuple(inside), asked, chat_turn.timed_out))
    return tuple(turns)


def run_sample(
    config: Config,
    scenario: Scenario,
    identity: QaUser,
    loki: Loki,
    run: str,
    judge: Judge,
    keep: bool,
) -> tuple[Verdict, list[str]]:
    who = Identity(config.user_id, config.company_id)
    chat_turns: list[ChatTurn] = []
    chat_id = None
    verify = scenario.live.get("verify")
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def verified() -> list[str]:
        if not isinstance(verify, str):
            return []
        tenant = Tenant(
            config.people, scenario.persona, run, graph.client_for, keep, config.shared, started
        )
        return VERIFIERS[verify](tenant)

    asks = scenario.asks_for(run, config.shared)
    try:
        for ask in asks:
            turn = run_turn(
                who,
                assistant_id=config.assistant_id,
                title=f"QA {run} {scenario.id}",
                prompt=ask,
                known_tools=frozenset(TOOL_NAMES),
                approve=approver(scenario),
                chat_id=chat_id,
            )
            chat_turns.append(turn)
            chat_id = turn.chat_id
            if turn.timed_out:
                break
        calls = loki.settled_calls(chat_turns[0].started_ns, chat_turns[-1].ended_ns + _WINDOW_NS)
        turns = graded_turns(chat_turns, calls, identity.subject)
    except Exception as error:  # noqa: BLE001 - a broken capture keeps the finding of the tenant check
        hard = ("verify",) if verified() else ()
        void = f"error:{type(error).__name__}"
        return Verdict(hard, False, None, None, void), [turn.text for turn in chat_turns]
    void = platform_error([turn.text for turn in chat_turns])
    verify_error = None
    try:
        problems = verified()
    except Exception as error:  # noqa: BLE001 - a broken tenant check keeps the grade of the calls
        problems, verify_error = [], f"verify_error:{type(error).__name__}"
    question = scenario.live.get("judge")
    judged = (
        judge(str(question), asks[-1], turns[-1].text)
        if isinstance(question, str) and turns and not void
        else None
    )
    if isinstance(question, str) and judged is None and not void:
        void = "judge"
    verdict = grade(scenario.entry, Run(turns, tuple(problems) or None, judged, void))
    if verify_error and not verdict.hard and not verdict.void:
        verdict = replace(verdict, void=verify_error)
    return verdict, [turn.text for turn in chat_turns]


def run_scenario(
    config: Config,
    scenario: Scenario,
    identity: QaUser,
    loki: Loki,
    options: argparse.Namespace,
    judge: Judge,
    offered: frozenset[str] | None = None,
) -> tuple[Result, list[dict[str, object]]]:
    result = Result(scenario.id, scenario.persona, "skip")
    entry = scenario.entry
    missing = not_offered(entry, offered) if offered is not None else []
    if missing:
        result.reasons.append(f"the space does not offer {', '.join(missing)}")
        return result, []
    if scenario.needs_shared and not config.shared:
        result.reasons.append("set SEED_SHARED_UPN to the shared mailbox of the dogfood tenant")
        return result, []
    if identity.persona == OTHER and scenario.needs_shared:
        result.reasons.append(
            "the QA user is not a tester, so it has no access to the shared mailbox"
        )
        return result, []
    if identity.persona == OTHER and scenario.writes:
        result.reasons.append("the QA user is not a tester, so a write cannot be verified")
        return result, []
    if identity.persona == OTHER:
        live = {
            key: value for key, value in scenario.live.items() if key not in {"answer", "judge"}
        }
        entry = {**scenario.entry, "live": live}
    elif scenario.persona != identity.persona:
        result.reasons.append(f"the QA user is {identity.persona}, not {scenario.persona}")
        return result, []
    verdicts: list[Verdict] = []
    transcripts: list[dict[str, object]] = []
    for sample in range(options.samples or scenario.samples):
        run = f"{run_id()}s{sample}"
        try:
            verdict, texts = run_sample(
                config, replace(scenario, entry=entry), identity, loki, run, judge, options.keep
            )
        except Exception as error:  # noqa: BLE001 - one broken sample must not stop the run
            verdict, texts = Verdict((), False, None, None, f"error:{type(error).__name__}"), []
        verdicts.append(verdict)
        transcripts.append({"scenario": scenario.id, "run": run, "answers": texts})
        result.samples.append(
            {
                "hard": list(verdict.hard),
                "chain": verdict.chain,
                "answer": verdict.answer,
                "judge": verdict.judge,
                "void": verdict.void,
                "missing_step": verdict.missing_step,
                "tools": [f"{turn}:{name}" for turn, name in verdict.seen],
            }
        )
    total = score(verdicts)
    result.gate = gate(total)
    result.score = _score_dict(total)
    result.status = {"pass": "pass", "fail": "fail", "void": "void"}[result.gate]
    result.reasons = sorted(total.hard) + sorted(
        {f"void:{verdict.void}" for verdict in verdicts if verdict.void}
    )
    return result, transcripts


def _score_dict(total: Score) -> dict[str, object]:
    return {
        "samples": total.samples,
        "void": total.void,
        "hard": sorted(total.hard),
        "chain": total.chain,
        "outcome": total.outcome,
        "disputed": total.disputed,
    }


def write_reports(
    run: str, results: Sequence[Result], transcripts: Sequence[Mapping[str, object]], code: int
) -> Path:
    folder = CACHE / run
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    summary = {
        "run": run,
        "exit_code": code,
        "results": [asdict(replace(result, samples=[])) for result in results],
        "report": str(folder / "report.json"),
    }
    for name, payload in (
        ("summary.json", summary),
        ("report.json", {"results": [asdict(r) for r in results], "answers": transcripts}),
    ):
        path = folder / name
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        path.chmod(0o600)
    return folder / "summary.json"


def exit_code(results: Sequence[Result]) -> int:
    ran = [result for result in results if result.status != "skip"]
    if any(result.status == "fail" for result in ran):
        return FAIL
    if not ran:
        return NEEDS_HUMAN
    if all(result.status == "void" for result in ran):
        return PLATFORM
    return PASS


def chosen(options: argparse.Namespace) -> list[Scenario]:
    return [
        scenario
        for scenario in scenarios()
        if (not options.only or scenario.id in options.only)
        and not (options.read_only and scenario.writes)
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "list", "run", "forget"])
    parser.add_argument("--only", nargs="+", default=[], metavar="ID")
    parser.add_argument("--read-only", action="store_true", help="skip the scenarios that write")
    parser.add_argument("--samples", type=int, default=0, help="override the samples of each entry")
    parser.add_argument("--keep", action="store_true", help="do not delete what the scenarios made")
    parser.add_argument(
        "--any-account",
        action="store_true",
        help="when the QA user is no tester, grade the tool choice of the read-only scenarios",
    )
    options = parser.parse_args(argv)

    unknown = sorted(set(options.only) - {scenario.id for scenario in scenarios()})
    if unknown:
        print(f"no live scenario has the id: {', '.join(unknown)}", file=sys.stderr)
        return NEEDS_HUMAN
    selected = chosen(options)
    if options.command == "list":
        for scenario in selected:
            kind = "write" if scenario.writes else "read"
            turns = len(scenario.asks)
            print(f"{scenario.id}  {scenario.persona:4}  {kind:5}  turns={turns}  {scenario.title}")
        return PASS

    config = configure(read_env(ENV_FILES))
    if isinstance(config, list):
        print("\n".join(config), file=sys.stderr)
        return NEEDS_HUMAN
    if options.command == "forget":
        _identity_file(config).unlink(missing_ok=True)
        return PASS
    loki = Loki(config.loki_url)
    identity, problems = readiness(config, loki)
    for problem in problems:
        print(f"needs a person: {problem}", file=sys.stderr)
    if identity is None:
        return NEEDS_HUMAN
    print(f"QA user: {identity.persona}")
    if identity.persona == OTHER and not options.any_account:
        print(f"needs a person: {NOT_A_TESTER}", file=sys.stderr)
        return NEEDS_HUMAN
    offered = offered_tools(config)
    if absent := sorted(
        {name for scenario in selected for name in not_offered(scenario.entry, offered)}
    ):
        print(f"the space does not offer: {', '.join(absent)}")
    if options.command == "check":
        return PASS

    run = run_id()
    judge = command_judge()
    results: list[Result] = []
    transcripts: list[dict[str, object]] = []
    for scenario in selected:
        result, answers = run_scenario(config, scenario, identity, loki, options, judge, offered)
        results.append(result)
        transcripts += answers
        line = f"{result.status:4}  {scenario.id}"
        if result.score:
            s = result.score
            line += f"  chain {s['chain']}/{s['samples']}  outcome {s['outcome']}/{s['samples']}"
            line += f"  disputed {s['disputed']}" if s["disputed"] else ""
        print(line + (f"  {', '.join(result.reasons)}" if result.reasons else ""))
    code = exit_code(results)
    print(f"summary: {write_reports(run, results, transcripts, code)}")
    return code


if __name__ == "__main__":
    sys.exit(main())
