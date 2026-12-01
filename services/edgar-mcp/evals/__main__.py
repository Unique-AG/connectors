"""`uv run python -m evals tools|agent [--cases 1,4-7]`, against a server already running.

Each run writes `evals/runs/<time>-<mode>/`: `results.json`, `summary.md` and, for `agent`, each
case's event stream in `transcripts/`. The summary is printed too. The exit code is 1 when a case
failed.
"""

import argparse
import asyncio
from datetime import datetime
from datetime import UTC
import json
from pathlib import Path
import sys
from typing import Literal

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import McpError
import httpx2
from pydantic import BaseModel

from evals.agent import AgentRun
from evals.agent import AgentSettings
from evals.agent import Grade
from evals.agent import grade
from evals.agent import prepare_workspace
from evals.agent import run_case
from evals.cases import CASES
from evals.cases import UseCase
from evals.tool_checks import CallRecord
from evals.tool_checks import CaseAbortedError
from evals.tool_checks import CHECKS
from evals.tool_checks import Limits
from evals.tool_checks import Probe

RUNS = Path(__file__).parent / "runs"


class Options(BaseModel):
    mode: Literal["tools", "agent"]
    cases: str | None
    url: str
    max_seconds: float
    max_bytes: int
    model: str
    agent_binary: str
    concurrency: int
    timeout: float
    workspace: Path


class ToolCaseResult(BaseModel):
    case_id: int
    title: str
    passed: bool
    failures: list[str]
    calls: list[CallRecord]


class AgentCaseResult(BaseModel):
    case_id: int
    title: str
    grade: Grade
    run: AgentRun


class CaseSelectionError(ValueError):
    """`--cases` names a case that doesn't exist, a reversed range, or nothing."""


def selected(spec: str | None) -> list[UseCase]:
    if spec is None:
        return list(CASES)
    known = {case.id for case in CASES}
    ids: set[int] = set()
    for part in spec.split(","):
        first, _, last = part.strip().partition("-")
        if not first.isdigit() or (last and not last.isdigit()):
            raise CaseSelectionError(f"{part!r} is not an id or a range such as 4-7")
        start, end = int(first), int(last or first)
        if end < start:
            raise CaseSelectionError(f"{part!r} runs backwards")
        if unknown := sorted(set(range(start, end + 1)) - known):
            raise CaseSelectionError(f"no case has the id {unknown[0]}; ids run 1 to {max(known)}")
        ids.update(range(start, end + 1))
    return [case for case in CASES if case.id in ids]


async def run_tools(cases: list[UseCase], url: str, limits: Limits) -> list[ToolCaseResult]:
    results: list[ToolCaseResult] = []
    async with Client(StreamableHttpTransport(url), timeout=120) as client:
        for case in cases:
            probe = Probe(client, limits)
            try:
                await CHECKS[case.id](probe)
            except CaseAbortedError as aborted:
                probe.expect(False, str(aborted))
            except (McpError, httpx2.HTTPError) as failed:
                probe.expect(False, f"the call failed: {type(failed).__name__}: {failed}")
            except (AssertionError, KeyError, TypeError) as shape:
                probe.expect(False, f"unexpected result shape: {type(shape).__name__}: {shape}")
            results.append(
                ToolCaseResult(
                    case_id=case.id,
                    title=case.title,
                    passed=not probe.failures,
                    failures=probe.failures,
                    calls=probe.calls,
                )
            )
            write(f"{_mark(not probe.failures)} {case.id:>2} {case.title}\n")
    return results


async def run_agent(
    cases: list[UseCase], settings: AgentSettings, *, out: Path, concurrency: int
) -> list[AgentCaseResult]:
    transcripts = out / "transcripts"
    transcripts.mkdir(parents=True)
    prepare_workspace(settings)
    slots = asyncio.Semaphore(concurrency)

    async def one(case: UseCase) -> AgentCaseResult:
        async with slots:
            run = await run_case(case, settings, transcripts / f"{case.id:02}.jsonl")
        result = AgentCaseResult(case_id=case.id, title=case.title, grade=grade(case, run), run=run)
        write(f"{_mark(result.grade.passed)} {case.id:>2} {case.title} ({run.seconds:.0f} s)\n")
        return result

    return list(await asyncio.gather(*(one(case) for case in cases)))


def tools_summary(results: list[ToolCaseResult]) -> str:
    rows = [
        "| # | Use case | Result | Calls | Slowest | Largest | Failures |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        slowest = max((c.seconds for c in r.calls), default=0.0)
        largest = max((c.size_bytes for c in r.calls), default=0)
        rows.append(
            f"| {r.case_id} | {r.title} | {_mark(r.passed)} | {len(r.calls)} | {slowest:.1f} s "
            f"| {largest / 1000:.0f} kB | {'; '.join(r.failures)} |"
        )
    passed = sum(r.passed for r in results)
    return "\n".join([f"**{passed}/{len(results)} passed**", "", *rows]) + "\n"


def agent_summary(results: list[AgentCaseResult], model: str) -> str:
    rows = [
        "| # | Use case | Result | Edgar calls | Call errors | Time | Input tokens | Failures |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(results, key=lambda result: result.case_id):
        errors = sum(call.error is not None for call in r.run.calls)
        tokens = r.run.usage.get("inputTokens", 0) + r.run.usage.get("cacheReadTokens", 0)
        rows.append(
            f"| {r.case_id} | {r.title} | {_mark(r.grade.passed)} | {len(r.run.calls)} | {errors} "
            f"| {r.run.seconds:.0f} s | {tokens:,} | {'; '.join(r.grade.failures)} |"
        )
    passed = sum(r.grade.passed for r in results)
    total_tokens = sum(
        r.run.usage.get("inputTokens", 0) + r.run.usage.get("cacheReadTokens", 0) for r in results
    )
    header = f"**{passed}/{len(results)} passed** with `{model}`, {total_tokens:,} input tokens"
    return "\n".join([header, "", *rows]) + "\n"


def _mark(passed: bool) -> str:
    return "pass" if passed else "FAIL"


def write(line: str) -> None:
    sys.stdout.write(line)
    sys.stdout.flush()


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m evals", description=__doc__)
    parser.add_argument("mode", choices=["tools", "agent"])
    parser.add_argument("--cases", help="ids and ranges, e.g. 1,4-7; all when left out")
    parser.add_argument("--url", default="http://127.0.0.1:8000/mcp")
    parser.add_argument("--max-seconds", type=float, default=Limits().max_seconds)
    parser.add_argument("--max-bytes", type=int, default=Limits().max_bytes)
    parser.add_argument("--model", default="grok-4.7-medium-fast")
    parser.add_argument("--agent-binary", default="cursor-agent")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=600.0, help="seconds per agent run")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path.home() / ".cache" / "edgar-mcp-evals" / "cursor-workspace",
        help="the agent's workspace, where only edgar is enabled",
    )
    options = Options.model_validate(vars(parser.parse_args()))
    if options.concurrency < 1:
        parser.error("--concurrency must be 1 or more")
    try:
        cases = selected(options.cases)
    except CaseSelectionError as error:
        parser.error(f"--cases: {error}")
    out = RUNS / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{options.mode}"
    out.mkdir(parents=True)

    if options.mode == "tools":
        limits = Limits(max_seconds=options.max_seconds, max_bytes=options.max_bytes)
        tool_results = asyncio.run(run_tools(cases, options.url, limits))
        summary = tools_summary(tool_results)
        payload = [result.model_dump(mode="json") for result in tool_results]
        passed = all(result.passed for result in tool_results)
    else:
        settings = AgentSettings(
            binary=options.agent_binary,
            model=options.model,
            url=options.url,
            workspace=options.workspace,
            timeout_seconds=options.timeout,
        )
        agent_results = asyncio.run(
            run_agent(cases, settings, out=out, concurrency=options.concurrency)
        )
        summary = agent_summary(agent_results, options.model)
        payload = [result.model_dump(mode="json") for result in agent_results]
        passed = all(result.grade.passed for result in agent_results)

    (out / "results.json").write_text(json.dumps(payload, indent=2))
    (out / "summary.md").write_text(summary)
    write(f"\n{summary}\nWritten to {out}\n")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
