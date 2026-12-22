from collections.abc import Callable
from contextvars import ContextVar

# Set by a tool call that caps its requests: whether it may send one more, for a retry.
RETRY_GATE: ContextVar[Callable[[], bool] | None] = ContextVar("retry_gate", default=None)


def may_retry() -> bool:
    gate = RETRY_GATE.get()
    return gate is None or gate()
