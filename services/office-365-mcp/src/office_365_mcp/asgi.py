"""The five ASGI types, spelled so that a read off a scope is not an `Any`.

Local aliases replace Starlette's own types. `starlette/types.py:12-18` spells `Scope` and
`Message` as `MutableMapping[str, Any]`, so every read from one becomes an `Any` that this
service's type checking rejects.

This module holds the aliases so that `tracing.py`, which captures the trace context, and any
middleware added later spell them once: a type alias declared twice is two things that can drift.
This module imports nothing of this package, so any module can import it.
"""

from collections.abc import Awaitable, Callable, MutableMapping

__all__ = ["ASGIApp", "ASGIMessage", "ASGIReceive", "ASGIScope", "ASGISend"]

type ASGIScope = MutableMapping[str, object]
type ASGIMessage = MutableMapping[str, object]
type ASGIReceive = Callable[[], Awaitable[ASGIMessage]]
type ASGISend = Callable[[ASGIMessage], Awaitable[None]]
type ASGIApp = Callable[[ASGIScope, ASGIReceive, ASGISend], Awaitable[None]]
