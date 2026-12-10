"""`evals/` stays runnable: every use case has a tool check, and every tool, argument and enum
value a case expects an agent to use exists on the server.
"""

import json
from pathlib import Path

from pydantic import BaseModel
from pydantic import JsonValue
import pytest

from evals.__main__ import CaseSelectionError
from evals.__main__ import selected
from evals.agent import AgentRun
from evals.agent import grade
from evals.agent import McpCall
from evals.agent import parse_stream
from evals.cases import CASES
from evals.cases import ExpectedCall
from evals.cases import UseCase
from evals.tool_checks import CHECKS

SURFACE = Path(__file__).parent / "surface.generated.json"


class Surface(BaseModel):
    tools: list[dict[str, JsonValue]]


def input_schemas() -> dict[str, dict[str, JsonValue]]:
    tools = Surface.model_validate_json(SURFACE.read_text()).tools
    schemas: dict[str, dict[str, JsonValue]] = {}
    for tool in tools:
        schema = tool["inputSchema"]
        name = tool["name"]
        assert isinstance(schema, dict)
        assert isinstance(name, str)
        properties = schema["properties"]
        assert isinstance(properties, dict)
        schemas[name] = properties
    return schemas


def allowed_values(prop: JsonValue) -> set[str] | None:
    assert isinstance(prop, dict)
    enum = prop.get("enum")
    if isinstance(enum, list):
        return {str(value) for value in enum}
    options = prop.get("anyOf")
    if isinstance(options, list):
        for option in options:
            found = allowed_values(option)
            if found is not None:
                return found
    return None


def every_expected_call() -> list[tuple[int, ExpectedCall]]:
    return [(case.id, c) for case in CASES for c in (*case.calls, *case.any_of)]


def test_cases_are_numbered_one_to_forty() -> None:
    assert [case.id for case in CASES] == list(range(1, 41))


def test_every_case_has_a_tool_check() -> None:
    assert sorted(CHECKS) == [case.id for case in CASES]


@pytest.mark.parametrize(("case_id", "expected"), every_expected_call())
def test_expected_calls_name_real_tools_arguments_and_values(
    case_id: int, expected: ExpectedCall
) -> None:
    schemas = input_schemas()
    assert expected.tool in schemas, f"case {case_id}: no tool {expected.tool}"
    properties = schemas[expected.tool]
    for name, want in expected.args.items():
        assert name in properties, f"case {case_id}: {expected.tool} has no argument {name}"
        allowed = allowed_values(properties[name])
        if allowed is not None and isinstance(want, str):
            assert want in allowed, f"case {case_id}: {name}={want} is not one of {allowed}"


def test_forbidden_tools_exist() -> None:
    schemas = input_schemas()
    assert all(tool in schemas for case in CASES for tool in case.forbid)


def event(kind: str, body: dict[str, JsonValue]) -> str:
    return json.dumps({"type": "tool_call", "subtype": "completed", "tool_call": {kind: body}})


def mcp_event(tool: str, args: dict[str, JsonValue], result: dict[str, JsonValue]) -> str:
    return event(
        "mcpToolCall",
        {"args": {"providerIdentifier": "edgar", "toolName": tool, "args": args}, "result": result},
    )


FILING_URL = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/a.htm"


def test_parse_stream_reads_mcp_calls_answer_and_usage_and_skips_other_lines() -> None:
    lines = [
        event("getMcpToolsToolCall", {"args": {"server": "edgar"}}),
        mcp_event("find_company", {"query": "Nvidia"}, {"success": {"isError": False}}),
        mcp_event("list_filings", {"company": "x"}, {"rejected": {"reason": "no"}}),
        event("readToolCall", {"args": {"path": "a"}}),
        "A new version of Cursor Agent is available.",
        json.dumps({"type": "result", "result": "done", "usage": {"inputTokens": 12}}),
    ]

    run = parse_stream(7, lines)

    assert [(c.tool, c.error is None) for c in run.calls] == [
        ("find_company", True),
        ("list_filings", False),
    ]
    assert run.other_tools == ["readToolCall"]
    assert run.answer == "done"
    assert run.usage == {"inputTokens": 12}
    assert run.error is None


def run_with(answer: str, calls: list[McpCall]) -> AgentRun:
    return AgentRun(case_id=1, answer=answer, calls=calls)


def made(tool: str, args: dict[str, JsonValue], result: str = "") -> McpCall:
    return McpCall(server="edgar", tool=tool, args=args, error=None, result=result)


CASE = UseCase(
    id=1,
    group="edge cases",
    title="A test case",
    prompt="?",
    calls=(ExpectedCall(tool="list_filings", args={"forms": ["10-K"], "company": "x"}),),
    budget=2,
    must=(r"fiscal",),
)


def test_grade_passes_a_run_that_meets_the_case() -> None:
    run = run_with(
        f"Fiscal year, see {FILING_URL}.",
        [made("list_filings", {"forms": ["10-K", "10-Q"], "company": "X"}, FILING_URL)],
    )

    assert grade(CASE, run).failures == []


def test_grade_lists_each_way_a_run_falls_short() -> None:
    invented = "https://www.sec.gov/cgi-bin/browse-edgar?CIK=1"
    run = run_with(
        f"Calendar year, see {invented}",
        [
            made("list_filings", {"forms": ["10-Q"]}),
            made("find_company", {}),
            made("find_company", {}),
        ],
    )

    assert grade(CASE, run).failures == [
        "no list_filings(forms=['10-K'], company=x)",
        "3 edgar calls, over the budget of 2",
        "answer lacks /fiscal/",
        f"links no tool result gave: ['{invented}']",
    ]


def test_grade_counts_a_link_that_only_begins_a_returned_one_as_invented() -> None:
    returned = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/a-20260926.htm"
    cut = returned.removesuffix(".htm")
    run = run_with(
        f"Fiscal year, see {cut}.",
        [made("list_filings", {"forms": ["10-K"], "company": "x"}, json.dumps({"url": returned}))],
    )

    assert grade(CASE, run).failures == [f"links no tool result gave: ['{cut}']"]


def test_grade_accepts_a_returned_link_with_a_trailing_slash_or_full_stop() -> None:
    run = run_with(
        f"Fiscal year, see {FILING_URL}/.",
        [
            made(
                "list_filings", {"forms": ["10-K"], "company": "x"}, json.dumps({"url": FILING_URL})
            )
        ],
    )

    assert grade(CASE, run).failures == []


def test_the_outside_edgar_case_accepts_cannot_as_a_refusal() -> None:
    (case,) = [case for case in CASES if case.id == 39]
    answer = "I cannot provide Microsoft's share price, P/E or consensus estimate from EDGAR."

    assert grade(case, run_with(answer, [])).failures == []


def test_selects_ids_and_ranges() -> None:
    assert [case.id for case in selected("1,4-6")] == [1, 4, 5, 6]


@pytest.mark.parametrize("spec", ["41", "7-4", "1,41", "x", ""], ids=repr)
def test_refuses_a_selection_of_cases_that_do_not_exist(spec: str) -> None:
    with pytest.raises(CaseSelectionError):
        selected(spec)


def test_grade_reads_a_link_a_tool_ended_with_a_new_line_as_the_link() -> None:
    text = f"See {FILING_URL}\n"
    result = json.dumps({"content": [{"type": "text", "text": text}]})
    run = run_with(
        f"Fiscal year, see {FILING_URL}.",
        [made("list_filings", {"forms": ["10-K"], "company": "x"}, result)],
    )

    assert grade(CASE, run).failures == []
