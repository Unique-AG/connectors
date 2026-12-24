"""Read the tool calls of one user from the office-365-mcp log in QA Loki: names only, no values."""

import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import httpx

from scripts.qa.grade import UNKNOWN, Call

DEFAULT_LOKI = "https://qa-grafana.alpine-bowfin.ts.net/api/datasources/proxy/uid/P8E80F9AEF21F6940"
QUERY = (
    '{app="office-365-mcp", context="mcp_observability.tool_calls"} '
    '|~ "Tool call (completed|failed|cancelled)"'
)
_LIMIT = 1000
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_FIELD = re.compile(r'(\w+)=(\[[^\]]*\]|"[^"]*"|\S+)')
_SETTLE_SECONDS = 4.0
_POLLS = 6


@dataclass(frozen=True)
class LoggedCall:
    at_ns: int
    subject: str
    tool: str
    argument_names: tuple[str, ...]
    failed: bool

    def as_call(self) -> Call:
        return Call(
            self.tool, dict.fromkeys(self.argument_names, UNKNOWN), None, is_error=self.failed
        )


def parse_line(at_ns: int, line: str) -> LoggedCall | None:
    text = _ANSI.sub("", line)
    fields = {key: value for key, value in _FIELD.findall(text)}
    tool, subject = fields.get("tool"), fields.get("subject")
    if tool is None or subject is None:
        return None
    names = json.loads(fields.get("argument_names", "[]"))
    return LoggedCall(
        at_ns=at_ns,
        subject=subject.strip('"'),
        tool=tool.strip('"'),
        argument_names=tuple(str(name) for name in names),
        failed="Tool call failed" in text or "Tool call cancelled" in text,
    )


def parse_streams(payload: Mapping[str, object]) -> list[LoggedCall]:
    data = payload.get("data")
    streams = data.get("result", []) if isinstance(data, Mapping) else []
    calls = [
        parsed
        for stream in streams
        if isinstance(stream, Mapping)
        for at, line in stream.get("values", [])
        if (parsed := parse_line(int(at), str(line))) is not None
    ]
    return sorted(calls, key=lambda call: call.at_ns)


def subjects_between(calls: Sequence[LoggedCall], start_ns: int, end_ns: int) -> set[str]:
    return {call.subject for call in calls if start_ns <= call.at_ns <= end_ns}


class CaptureIncomplete(Exception):
    pass


class Loki:
    def __init__(self, base_url: str = DEFAULT_LOKI, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(base_url=base_url, timeout=30)

    def calls(self, start_ns: int, end_ns: int) -> list[LoggedCall]:
        answer = self._client.get(
            "/loki/api/v1/query_range",
            params={
                "query": QUERY,
                "start": str(start_ns),
                "end": str(end_ns),
                "limit": str(_LIMIT),
                "direction": "forward",
            },
        )
        answer.raise_for_status()
        payload = answer.json()
        data = payload.get("data", {})
        entries = sum(len(stream.get("values", [])) for stream in data.get("result", []))
        if entries >= _LIMIT:
            raise CaptureIncomplete(f"the log query returned {entries} lines, its limit")
        return parse_streams(payload)

    def settled_calls(self, start_ns: int, end_ns: int) -> list[LoggedCall]:
        previous: list[LoggedCall] | None = None
        for _ in range(_POLLS):
            time.sleep(_SETTLE_SECONDS)
            current = self.calls(start_ns, end_ns)
            if current == previous:
                return current
            previous = current
        return previous or []
