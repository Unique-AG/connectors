"""Each use case's question, asked to Cursor's headless agent connected to the server.

The agent runs in a workspace of its own, where `edgar` is the only MCP server enabled and shell
and file writes are denied, so a run shows what this server alone gets an agent to. Cursor keeps
those choices per workspace, so the user's own setup elsewhere is untouched. A run is graded in
code from its stream of events, as `cases.py` describes: no model judges it.
"""

import asyncio
from datetime import date
import json
from pathlib import Path
import re
import subprocess
import time
from typing import ClassVar

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import JsonValue
from pydantic import TypeAdapter
from pydantic import ValidationError

from evals.cases import ExpectedCall
from evals.cases import UseCase

type Json = dict[str, JsonValue]

_JSON = TypeAdapter(dict[str, JsonValue])
_SERVER = "edgar"
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_JSON_VALUE: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)
_SEC_LINK = re.compile(r"https?://(?:www\.)?sec\.gov/[^\s)\]>\"'`]+")
# Cursor's own way of finding an MCP tool's schema, not a call to the server.
_DISCOVERY = "getMcpToolsToolCall"


class AgentSettings(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    binary: str
    model: str
    url: str
    workspace: Path
    timeout_seconds: float = 600.0


class McpCall(BaseModel):
    server: str
    tool: str
    args: Json
    error: str | None
    result: str


class AgentRun(BaseModel):
    case_id: int
    answer: str = ""
    calls: list[McpCall] = []
    other_tools: list[str] = []
    usage: dict[str, int] = {}
    seconds: float = 0.0
    error: str | None = None


class Grade(BaseModel):
    case_id: int
    passed: bool
    failures: list[str]


def prepare_workspace(settings: AgentSettings) -> None:
    """Write the workspace's MCP config and permissions, and enable `edgar` alone in it."""
    cursor_dir = settings.workspace / ".cursor"
    cursor_dir.mkdir(parents=True, exist_ok=True)
    (cursor_dir / "mcp.json").write_text(
        json.dumps({"mcpServers": {_SERVER: {"url": settings.url}}}, indent=2)
    )
    others = [name for name in _configured_servers(settings) if name != _SERVER]
    for name in others:
        _cursor(settings, "mcp", "disable", name)
    _cursor(settings, "mcp", "enable", _SERVER)
    permissions = {
        "allow": [f"Mcp({_SERVER}:*)"],
        # `mcp list` leaves out the MCP servers of Cursor plugins, such as Atlassian's.
        "deny": [
            "Shell(*)",
            "Write(**)",
            "Mcp(plugin-*:*)",
            *(f"Mcp({name}:*)" for name in others),
        ],
    }
    (cursor_dir / "cli.json").write_text(json.dumps({"permissions": permissions}, indent=2))


def _configured_servers(settings: AgentSettings) -> list[str]:
    listing = _ANSI.sub("", _cursor(settings, "mcp", "list"))
    return [line.split(":", 1)[0].strip() for line in listing.splitlines() if ":" in line]


def _cursor(settings: AgentSettings, *args: str) -> str:
    completed = subprocess.run(
        [settings.binary, *args],
        cwd=settings.workspace,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return completed.stdout


async def run_case(case: UseCase, settings: AgentSettings, transcript: Path) -> AgentRun:
    prompt = (
        f"Today is {date.today().isoformat()}. Use the edgar MCP server's tools.\n\n{case.prompt}"
    )
    started = time.perf_counter()
    errors = transcript.with_suffix(".stderr")
    timed_out = False
    # The events go straight to the transcript, so a run cut off by the timeout keeps them.
    with transcript.open("wb") as out, errors.open("wb") as err:
        process = await asyncio.create_subprocess_exec(
            settings.binary,
            "-p",
            "--output-format",
            "stream-json",
            "--model",
            settings.model,
            "--trust",
            "--approve-mcps",
            "--workspace",
            str(settings.workspace),
            prompt,
            cwd=settings.workspace,
            stdout=out,
            stderr=err,
        )
        try:
            await asyncio.wait_for(process.wait(), timeout=settings.timeout_seconds)
        except TimeoutError:
            process.kill()
            await process.wait()
            timed_out = True
    run = parse_stream(case.id, transcript.read_text().splitlines())
    error = run.error
    if timed_out:
        error = f"timed out after {settings.timeout_seconds:.0f} s"
    elif process.returncode != 0:
        error = f"exit {process.returncode}: {errors.read_text()[-500:]}"
    return run.model_copy(update={"seconds": time.perf_counter() - started, "error": error})


def parse_stream(case_id: int, lines: list[str]) -> AgentRun:
    calls: list[McpCall] = []
    other_tools: list[str] = []
    answer = ""
    usage: dict[str, int] = {}
    error: str | None = None
    for line in lines:
        if not line.strip():
            continue
        try:
            event = _JSON.validate_json(line)
        except ValidationError:
            continue
        if event.get("type") == "tool_call" and event.get("subtype") == "completed":
            kind, body = _tool_call(event)
            if kind == "mcpToolCall":
                calls.append(_mcp_call(body))
            elif kind != _DISCOVERY:
                other_tools.append(kind)
        elif event.get("type") == "result":
            answer = str(event.get("result") or "")
            usage = {
                key: value
                for key, value in _object(event.get("usage")).items()
                if isinstance(value, int)
            }
            if event.get("is_error") is True:
                error = "the agent ended with an error"
    if not answer and error is None:
        error = "no answer"
    return AgentRun(
        case_id=case_id,
        answer=answer,
        calls=calls,
        other_tools=other_tools,
        usage=usage,
        error=error,
    )


def _object(value: JsonValue) -> Json:
    return value if isinstance(value, dict) else {}


def _tool_call(event: Json) -> tuple[str, Json]:
    tool_call = _object(event.get("tool_call"))
    kind = next((key for key in tool_call if key.endswith("ToolCall")), "unknown")
    return kind, _object(tool_call.get(kind))


def _mcp_call(body: Json) -> McpCall:
    args = _object(body.get("args"))
    result = _object(body.get("result"))
    success = _object(result.get("success"))
    error: str | None = None
    if not success:
        error = json.dumps(result)[:300]
    elif success.get("isError") is True:
        error = json.dumps(success.get("content"))[:300]
    return McpCall(
        server=str(args.get("providerIdentifier") or ""),
        tool=str(args.get("toolName") or ""),
        args=_object(args.get("args")),
        error=error,
        result=json.dumps(success),
    )


def grade(case: UseCase, run: AgentRun) -> Grade:
    if run.error is not None:
        return Grade(case_id=case.id, passed=False, failures=[run.error])
    edgar = [c for c in run.calls if c.server == _SERVER]
    failures = [
        f"no {_describe(expected)}"
        for expected in case.calls
        if not any(_matches(expected, c) for c in edgar)
    ]
    if case.any_of and not any(_matches(e, c) for e in case.any_of for c in edgar):
        failures.append(f"none of {', '.join(_describe(e) for e in case.any_of)}")
    failures += [f"called {c.tool}, which it shouldn't" for c in edgar if c.tool in case.forbid]
    if len(edgar) > case.budget:
        failures.append(f"{len(edgar)} edgar calls, over the budget of {case.budget}")
    foreign = sorted({c.server for c in run.calls if c.server != _SERVER})
    if foreign:
        failures.append(f"called other MCP servers: {foreign}")
    failures += [
        f"answer lacks /{pattern}/"
        for pattern in case.must
        if not re.search(pattern, run.answer, re.I)
    ]
    failures += [
        f"answer has /{pattern}/"
        for pattern in case.must_not
        if re.search(pattern, run.answer, re.I)
    ]
    links = [_link(match.group(0)) for match in _SEC_LINK.finditer(run.answer)]
    if case.cites and not links:
        failures.append("answer links no filing on sec.gov")
    returned = {
        _link(match.group(0))
        for c in edgar
        for text in _texts(c.result)
        for match in _SEC_LINK.finditer(text)
    }
    invented = sorted({link for link in links if link not in returned})
    if invented:
        failures.append(f"links no tool result gave: {invented[:3]}")
    return Grade(case_id=case.id, passed=not failures, failures=failures)


def _link(url: str) -> str:
    """`url` without the punctuation or trailing slash around it in text."""
    return url.rstrip(".,;:").rstrip("/")


def _texts(result: str) -> list[str]:
    """Every string in a tool result, decoded, with the JSON held in a string decoded in turn,
    so a link is read as the tool wrote it rather than with its JSON escapes.
    """
    try:
        value = _JSON_VALUE.validate_json(result)
    except ValidationError:
        return [result]
    return list(_strings(value))


def _strings(value: JsonValue) -> list[str]:
    if isinstance(value, str):
        return [value, *(_texts(value) if value.lstrip().startswith(("{", "[")) else [])]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    return []


def _matches(expected: ExpectedCall, made: McpCall) -> bool:
    if made.tool != expected.tool or made.error is not None:
        return False
    return all(_argument_matches(want, made.args.get(name)) for name, want in expected.args.items())


def _argument_matches(want: str | int | list[str], got: JsonValue) -> bool:
    if isinstance(want, list):
        given: set[str] = (
            {item.casefold() for item in got if isinstance(item, str)}
            if isinstance(got, list)
            else set()
        )
        return {item.casefold() for item in want} <= given
    if isinstance(want, str):
        return isinstance(got, str) and got.casefold() == want.casefold()
    return got == want


def _describe(expected: ExpectedCall) -> str:
    if not expected.args:
        return expected.tool
    return f"{expected.tool}({', '.join(f'{k}={v}' for k, v in expected.args.items())})"
