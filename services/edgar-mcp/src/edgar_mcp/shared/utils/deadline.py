"""A tool call's deadline, which every SEC request the call makes keeps to: the pacer waits for
a turn, and the request runs, only for the time the call has left.
"""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
import time

_DEADLINE: ContextVar[float | None] = ContextVar("call_deadline", default=None)


@contextmanager
def call_deadline(seconds: float) -> Generator[None]:
    """Gives the code inside `seconds` from now."""
    token = _DEADLINE.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _DEADLINE.reset(token)


def seconds_left() -> float | None:
    """The time the current call has left, which can be below zero; None outside a call."""
    deadline = _DEADLINE.get()
    return None if deadline is None else deadline - time.monotonic()
