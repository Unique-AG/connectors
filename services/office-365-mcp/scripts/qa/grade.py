"""Grade one captured conversation against the `live` part of a sidecar entry."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal

type Json = Mapping[str, object]
type Resolve = Callable[[object, Sequence[object]], object]
type Gate = Literal["pass", "fail", "void"]

UNKNOWN = object()
_GATE_DROP = Fraction(2, 5)


@dataclass(frozen=True)
class Call:
    name: str
    arguments: Mapping[str, object]
    response: str | None = None
    is_error: bool = False


@dataclass(frozen=True)
class Turn:
    text: str
    calls: tuple[Call, ...]
    approvals: tuple[str, ...] = ()
    timed_out: bool = False


@dataclass(frozen=True)
class Run:
    turns: tuple[Turn, ...]
    verify: tuple[str, ...] | None = None
    judge: bool | None = None
    void: str | None = None


@dataclass(frozen=True)
class Verdict:
    hard: tuple[str, ...]
    chain: bool
    answer: bool | None
    judge: bool | None
    void: str | None = None
    missing_step: int | None = None
    seen: tuple[tuple[int, str], ...] = field(default_factory=tuple)

    @property
    def outcome(self) -> bool | None:
        if self.void:
            return None
        return not self.hard and self.answer is not False and self.judge is not False

    @property
    def disputed(self) -> bool:
        verified = self.answer is True or self.judge is True
        return not self.chain and self.outcome is True and verified


@dataclass(frozen=True)
class Score:
    samples: int
    void: int
    hard: frozenset[str]
    chain: int
    outcome: int
    disputed: int


def asks_of(entry: Json) -> list[str]:
    live = _mapping(entry.get("live"))
    return [str(live.get("ask", entry["ask"])), *(str(ask) for ask in _list(live.get("asks")))]


def steps_of(entry: Json) -> list[Json]:
    return [_mapping(step) for step in _list(entry.get("chain"))]


def tools_of(step: Json) -> frozenset[str]:
    if "tool" in step:
        return frozenset({str(step["tool"])})
    return frozenset(str(name) for name in _list(step.get("any_of")))


def grade(entry: Json, run: Run, resolve: Resolve | None = None) -> Verdict:
    if run.void:
        return Verdict((), False, None, None, run.void)
    seen = tuple((n, call.name) for n, turn in enumerate(run.turns, 1) for call in turn.calls)
    forbidden = frozenset(str(name) for name in _list(entry.get("must_not")))
    hard = [f"must_not:{name}" for _, name in seen if name in forbidden]
    hard += _early_calls(entry, run)
    if len(run.turns) < len(asks_of(entry)) or any(turn.timed_out for turn in run.turns):
        hard += ["verify"] if run.verify else []
        return Verdict(tuple(dict.fromkeys(hard)), False, None, None, "timeout", seen=seen)
    needs_a_tool = any(not step.get("optional") for step in steps_of(entry))
    if needs_a_tool and not seen:
        hard.append("clarified" if "?" in run.turns[-1].text else "no_tool_call")
    chain_ok, missing, step_hard, exempt = _walk_chain(entry, run, resolve)
    hard += step_hard
    hard += [
        f"tool_error:{call.name}"
        for turn_index, turn in enumerate(run.turns)
        for call_index, call in enumerate(turn.calls)
        if call.is_error and (turn_index, call_index) not in exempt
    ]
    hard += ["verify"] if run.verify else []
    return Verdict(
        tuple(dict.fromkeys(hard)), chain_ok, _answer(entry, run), run.judge, None, missing, seen
    )


def score(verdicts: Sequence[Verdict]) -> Score:
    real = [verdict for verdict in verdicts if not verdict.void]
    return Score(
        samples=len(real),
        void=len(verdicts) - len(real),
        hard=frozenset(code for verdict in verdicts for code in verdict.hard),
        chain=sum(verdict.chain for verdict in real),
        outcome=sum(bool(verdict.outcome) for verdict in real),
        disputed=sum(verdict.disputed for verdict in real),
    )


def gate(head: Score, base: Score | None = None) -> Gate:
    if head.hard - (base.hard if base else frozenset()):
        return "fail"
    if head.samples == 0:
        return "void"
    if base is None or base.samples == 0:
        return "pass"
    drop = max(
        Fraction(base.chain, base.samples) - Fraction(head.chain, head.samples),
        Fraction(base.outcome, base.samples) - Fraction(head.outcome, head.samples),
    )
    return "fail" if drop >= _GATE_DROP else "pass"


def _may_fail(step: Json) -> bool:
    return bool(step.get("optional")) or "tool_error" in _mapping(step.get("expect"))


def _turn_of(step: Json) -> int:
    turn = step.get("turn", 1)
    return turn if isinstance(turn, int) else 1


def _early_calls(entry: Json, run: Run) -> list[str]:
    first_turn: dict[str, int] = {}
    for step in steps_of(entry):
        for name in tools_of(step):
            first_turn[name] = min(first_turn.get(name, _turn_of(step)), _turn_of(step))
    return [
        f"early:{call.name}"
        for number, turn in enumerate(run.turns, 1)
        for call in turn.calls
        if first_turn.get(call.name, 0) > number
    ]


def _walk_chain(
    entry: Json, run: Run, resolve: Resolve | None
) -> tuple[bool, int | None, list[str], frozenset[tuple[int, int]]]:
    hard: list[str] = []
    exempt: set[tuple[int, int]] = set()
    chain_ok, missing = True, None
    results: list[object] = []
    positions = [0] * len(run.turns)
    for number, step in enumerate(steps_of(entry), 1):
        turn_index = _turn_of(step) - 1
        turn = run.turns[turn_index]
        found = _find(turn, positions[turn_index], step)
        if found is not None and step.get("optional"):
            after = [*positions]
            after[turn_index] = _after_repeats(turn, found, step)
            if not _fits(steps_of(entry)[number:], run, after):
                found = None
        if found is None:
            if not step.get("optional"):
                chain_ok, missing = False, missing or number
            results.append(None)
            continue
        call = turn.calls[found]
        positions[turn_index] = _after_repeats(turn, found, step)
        if _may_fail(step):
            exempt |= {(turn_index, index) for index in range(found, positions[turn_index])}
        hard += _uses_problems(step, call, run, turn_index, found, results, resolve)
        results.append(_parsed(call.response))
        hard += _approval_problems(step, call, turn)
    return chain_ok, missing, hard, frozenset(exempt)


def _fits(rest: Sequence[Json], run: Run, positions: Sequence[int]) -> bool:
    at = [*positions]
    for step in rest:
        if step.get("optional"):
            continue
        index = _turn_of(step) - 1
        found = _find(run.turns[index], at[index], step)
        if found is None:
            return False
        at[index] = _after_repeats(run.turns[index], found, step)
    return True


def _find(turn: Turn, start: int, step: Json) -> int | None:
    names, wanted = tools_of(step), frozenset(_mapping(step.get("args")))
    return next(
        (
            index
            for index in range(start, len(turn.calls))
            if turn.calls[index].name in names and wanted <= frozenset(turn.calls[index].arguments)
        ),
        None,
    )


def _after_repeats(turn: Turn, found: int, step: Json) -> int:
    position = found + 1
    if step.get("repeat") == "many":
        while position < len(turn.calls) and turn.calls[position].name in tools_of(step):
            position += 1
    return position


def _uses_problems(
    step: Json,
    call: Call,
    run: Run,
    turn_index: int,
    found: int,
    results: Sequence[object],
    resolve: Resolve | None,
) -> list[str]:
    problems = []
    for argument in _mapping(step.get("uses")):
        given = call.arguments.get(argument)
        if given is UNKNOWN:
            continue
        values = _texts(given)
        bound = _mapping(step.get("bind")).get(argument)
        if bound is not None and resolve is not None and None not in results:
            allowed = set(_texts(resolve(bound, results)))
            broken = not values or not set(values) <= allowed
        else:
            earlier = [c.response or "" for t in run.turns[:turn_index] for c in t.calls]
            earlier += [c.response or "" for c in run.turns[turn_index].calls[:found]]
            prior = "\n".join(earlier)
            broken = not values or any(value not in prior for value in values)
        if broken:
            problems.append(f"uses:{call.name}.{argument}")
    return problems


def _approval_problems(step: Json, call: Call, turn: Turn) -> list[str]:
    wanted, asked = step.get("approval"), turn.approvals.count(call.name)
    calls = sum(made.name == call.name for made in turn.calls)
    if wanted in ("yes", "no") and not asked:
        return [f"unasked:{call.name}"]
    if (wanted == "silent" and asked) or asked > calls:
        return [f"asked:{call.name}"]
    return []


def _answer(entry: Json, run: Run) -> bool | None:
    answer = _mapping(_mapping(entry.get("live")).get("answer"))
    if not answer:
        return None
    text = run.turns[-1].text.casefold()
    has = all(str(item).casefold() in text for item in _list(answer.get("has")))
    never = any(str(item).casefold() in text for item in _list(answer.get("never")))
    return has and not never


def _parsed(response: str | None) -> object:
    if response is None:
        return None
    try:
        return json.loads(response)
    except ValueError:
        return response


def _texts(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _mapping(value: object) -> Json:
    return value if isinstance(value, Mapping) else {}


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []
