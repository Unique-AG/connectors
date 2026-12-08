from collections.abc import Awaitable, Callable
import hashlib
import json
from typing import Literal

from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from mcp.server.request_state import RequestStateSecurity
from mcp_configs import ElicitationSettings
from mcp_configs import Toggle
from mcp_types import ElicitRequest
from mcp_types import ElicitRequestFormParams
from mcp_types import ElicitResult
from mcp_types import InputRequiredResult
from pydantic import BaseModel

type Decision = Literal["proceed", "declined"] | InputRequiredResult
type Question = str | Callable[[], Awaitable[str]]

_QUESTION = "confirm"
_FIRST_MODERN_PROTOCOL = "2026-07-28"
# The sealed state outlives the question by this long, so a late answer is told it is stale
# rather than refused without a word.
_GRACE_SECONDS = 60
_APPROVAL_SCHEMA: dict[str, object] = {
    "properties": {
        "approve": {
            "default": False,
            "title": "I approve this change",
            "type": "boolean",
        }
    },
    "required": ["approve"],
    "type": "object",
}
_DECLINED = (
    "The user did not approve the change, so nothing was changed. This is not a failure: say "
    "that it was not approved, and do not call this tool again unless the user asks."
)


def request_state_security(settings: ElicitationSettings) -> RequestStateSecurity:
    """Seals each question's `request_state` under the shared keys, so the answer opens on any
    replica. Without keys, only the process that asked can open it.
    """
    ttl = settings.timeout_before_cancel_seconds + _GRACE_SECONDS
    keys = [key.get_secret_value() for key in settings.request_state_keys]
    return (
        RequestStateSecurity(keys=keys, ttl=ttl)
        if keys
        else RequestStateSecurity.ephemeral(ttl=ttl)
    )


def request_digest(**fields: object) -> str:
    """Identifies one request by its inputs, so an answer cannot approve a different one."""
    payload = json.dumps(fields, sort_keys=True, default=_jsonable)
    return hashlib.sha256(payload.encode()).hexdigest()


def approval_digest(*, tool: str, user_id: str, space_id: str, **arguments: object) -> str:
    """Ties an answer to the tool, the user, the space and every argument of the call."""
    return request_digest(tool=tool, user_id=user_id, space_id=space_id, arguments=arguments)


async def ask_first(
    ctx: Context,
    *,
    toggle: Toggle,
    about: str,
    question: Question,
) -> InputRequiredResult | None:
    """Return the question to hand to the client, or None when the change may go ahead.

    `question` is the text, or a function that builds it, so the reads it needs are made only
    when a question is going to be shown. Raises a `ToolError` once the user has declined.
    """
    if not _asks(ctx, toggle):
        return None
    shown = "" if _has_answer(ctx) else await _text(question)
    decision = confirm_change(ctx, toggle=toggle, about=about, message=shown)
    if isinstance(decision, InputRequiredResult):
        return decision
    if decision == "declined":
        raise ToolError(_DECLINED)
    return None


def confirm_change(ctx: Context, *, toggle: Toggle, about: str, message: str) -> Decision:
    """Ask the user to approve a change, or say the change may go ahead without asking.

    Only a client on the `2026-07-28` protocol or later can be asked: it gets the question
    back as an `InputRequiredResult` and retries the call with the answer. An older client
    cannot be asked without a stateful server, so the client's own confirmation, which the
    Unique platform gives every tool without `readOnlyHint`, is the check there.
    """
    if not _asks(ctx, toggle):
        return "proceed"
    answer = (ctx.input_responses or {}).get(_QUESTION)
    if answer is None:
        return InputRequiredResult(
            input_requests={
                _QUESTION: ElicitRequest(
                    params=ElicitRequestFormParams(
                        message=message, requested_schema=_APPROVAL_SCHEMA
                    )
                )
            },
            request_state=about,
        )
    if ctx.request_state != about:
        raise ToolError(
            "That answer was given for a different request, so nothing was changed. Ask the "
            "user again and call this tool with exactly what they approve."
        )
    approved = (
        isinstance(answer, ElicitResult)
        and answer.action == "accept"
        and (answer.content or {}).get("approve") is True
    )
    return "proceed" if approved else "declined"


def _asks(ctx: Context, toggle: Toggle) -> bool:
    request = ctx.request_context
    return (
        toggle is not Toggle.DISABLED
        and request is not None
        and request.protocol_version >= _FIRST_MODERN_PROTOCOL
    )


def _has_answer(ctx: Context) -> bool:
    return (ctx.input_responses or {}).get(_QUESTION) is not None


async def _text(question: Question) -> str:
    return question if isinstance(question, str) else await question()


def _jsonable(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    raise TypeError(f"Cannot identify a request by a {type(value).__name__}")
