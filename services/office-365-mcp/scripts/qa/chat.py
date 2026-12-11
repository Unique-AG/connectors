"""Drive one Unique chat turn through the public API and answer every approval in it."""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import unique_sdk

POLL_SECONDS = 1.5
TURN_TIMEOUT_SECONDS = 300


@dataclass(frozen=True)
class Identity:
    user_id: str
    company_id: str


@dataclass(frozen=True)
class Approval:
    tool: str
    source: str
    question: str
    answer: Mapping[str, Any] | None


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: Mapping[str, Any]
    response: str | None


@dataclass(frozen=True)
class Turn:
    chat_id: str
    message_id: str
    text: str
    approvals: tuple[Approval, ...]
    tool_calls: tuple[ToolCall, ...]
    tool_call_source: str
    timed_out: bool = False
    started_ns: int = 0
    ended_ns: int = 0
    notes: tuple[str, ...] = field(default_factory=tuple)


def bare_tool_name(name: str, known: frozenset[str]) -> str:
    """node-chat shows a tool as `<serverId>_<tool>`; return the tool name the server defines."""
    if name in known:
        return name
    return next(
        (tool for tool in sorted(known, key=len, reverse=True) if name.endswith(f"_{tool}")), name
    )


def agreeing_content(schema: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Pick the first offered choice of each property, which is the agree choice in office-365-mcp."""
    properties = (schema or {}).get("properties") or {}
    if not properties:
        return None
    return {name: _first_choice(spec) for name, spec in properties.items()}


def _first_choice(spec: Mapping[str, Any]) -> Any:
    if "const" in spec:
        return spec["const"]
    if spec.get("enum"):
        return spec["enum"][0]
    options = spec.get("oneOf") or spec.get("anyOf") or []
    consts = [option["const"] for option in options if "const" in option]
    if consts:
        return consts[0]
    if "default" in spec:
        return spec["default"]
    if spec.get("type") == "boolean":
        return True
    raise ValueError(f"no choice to agree with in {spec!r}")


def run_turn(
    who: Identity,
    *,
    assistant_id: str,
    title: str,
    prompt: str,
    known_tools: frozenset[str],
    approve: Callable[[Approval], bool] = lambda _: True,
    chat_id: str | None = None,
) -> Turn:
    chat = (
        chat_id
        or unique_sdk.Space.create_chat(
            who.user_id, who.company_id, title=title, assistantId=assistant_id
        )["id"]
    )
    started_ns = time.time_ns()
    unique_sdk.Space.create_message(
        who.user_id,
        who.company_id,
        chatId=chat,
        assistantId=assistant_id,
        text=prompt,
        autoApproveElicitation=False,
    )
    approvals: list[Approval] = []
    answered: set[str] = set()
    deadline = time.monotonic() + TURN_TIMEOUT_SECONDS
    latest: Mapping[str, Any] = {}
    while time.monotonic() < deadline:
        approvals.extend(_answer_pending(who, chat, answered, known_tools, approve))
        latest = unique_sdk.Space.get_latest_message(who.user_id, who.company_id, chat)
        if latest.get("role") == "ASSISTANT" and (
            latest.get("completedAt") or latest.get("stoppedStreamingAt")
        ):
            break
        time.sleep(POLL_SECONDS)
    else:
        return _turn(who, chat, latest, approvals, known_tools, (started_ns, True))
    return _turn(who, chat, latest, approvals, known_tools, (started_ns, False))


def _answer_pending(
    who: Identity,
    chat_id: str,
    answered: set[str],
    known_tools: frozenset[str],
    approve: Callable[[Approval], bool],
) -> list[Approval]:
    pending = unique_sdk.Elicitation.get_pending_elicitations(who.user_id, who.company_id)
    items = pending if isinstance(pending, list) else pending.get("elicitations", [])
    found = []
    for item in items:
        if item.get("chatId") != chat_id or item["id"] in answered:
            continue
        content = agreeing_content(item.get("schema"))
        approval = Approval(
            tool=bare_tool_name(item.get("toolName") or "", known_tools),
            source=item.get("source", ""),
            question=item.get("message", ""),
            answer=content,
        )
        agreed = approve(approval)
        unique_sdk.Elicitation.respond_to_elicitation(
            who.user_id,
            who.company_id,
            elicitationId=item["id"],
            action="ACCEPT" if agreed else "DECLINE",
            **({"content": content} if agreed and content else {}),
        )
        answered.add(item["id"])
        found.append(approval)
    return found


def _turn(
    who: Identity,
    chat_id: str,
    latest: Mapping[str, Any],
    approvals: list[Approval],
    known_tools: frozenset[str],
    timing: tuple[int, bool],
) -> Turn:
    started_ns, timed_out = timing
    message_id = latest.get("id", "")
    calls, source = _tool_calls(who, message_id, latest, known_tools)
    return Turn(
        chat_id=chat_id,
        message_id=message_id,
        text=latest.get("text") or "",
        approvals=tuple(approvals),
        tool_calls=calls,
        tool_call_source=source,
        timed_out=timed_out,
        started_ns=started_ns,
        ended_ns=time.time_ns(),
    )


def _tool_calls(
    who: Identity, message_id: str, latest: Mapping[str, Any], known_tools: frozenset[str]
) -> tuple[tuple[ToolCall, ...], str]:
    if message_id:
        stored = unique_sdk.MessageTool.get_message_tools(
            who.user_id, who.company_id, messageIds=message_id
        )
        rows = sorted(
            stored.get("data", []), key=lambda row: (row["roundIndex"], row["sequenceIndex"])
        )
        if rows:
            return tuple(
                ToolCall(
                    name=bare_tool_name(row["functionName"], known_tools),
                    arguments=row.get("arguments") or {},
                    response=(row.get("response") or {}).get("content"),
                )
                for row in rows
            ), "messages/tools"
    debug_tools = ((latest.get("debugInfo") or {}).get("tools")) or []
    if debug_tools:
        return tuple(
            ToolCall(
                name=bare_tool_name(
                    (tool.get("info") or {}).get("mcp_tool") or tool.get("name", ""), known_tools
                ),
                arguments=(tool.get("info") or {}).get("arguments") or {},
                response=None,
            )
            for tool in debug_tools
        ), "debugInfo"
    return (), "none"
