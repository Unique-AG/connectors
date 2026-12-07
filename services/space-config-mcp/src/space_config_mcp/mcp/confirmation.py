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

type Decision = Literal["proceed", "declined"] | InputRequiredResult

_QUESTION = "confirm"
_FIRST_MODERN_PROTOCOL = "2026-07-28"
# The sealed state outlives the question by this long, so a late answer is told it is stale
# rather than refused without a word.
_GRACE_SECONDS = 60
_APPROVAL_SCHEMA: dict[str, object] = {
    "properties": {
        "approve": {
            "default": False,
            "title": "I approve this change for every user of the space",
            "type": "boolean",
        }
    },
    "required": ["approve"],
    "type": "object",
}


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


def request_digest(**fields: str | bool | None) -> str:
    """Identifies one request by its inputs, so an answer cannot approve a different one."""
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def confirm_switch(
    ctx: Context,
    *,
    settings: ElicitationSettings,
    about: str,
    message: str,
) -> Decision:
    """Ask the user to approve a change, or say the change may go ahead without asking.

    Only a client on the `2026-07-28` protocol or later can be asked: it gets the question
    back as an `InputRequiredResult` and retries the call with the answer. An older client
    cannot be asked without a stateful server, so the client's own confirmation, which the
    Unique platform gives every tool without `readOnlyHint`, is the check there.
    """
    if settings.for_data_modification is Toggle.DISABLED or not _asks_this_client(ctx):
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


def _asks_this_client(ctx: Context) -> bool:
    request = ctx.request_context
    return request is not None and request.protocol_version >= _FIRST_MODERN_PROTOCOL
