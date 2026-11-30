"""What the SEC client needs from storage, without importing it: a cache of the SEC's answers and
a pacer that keeps every process of the deployment within one SEC budget.
"""

from contextlib import AbstractAsyncContextManager
import math
from typing import Protocol, runtime_checkable

from pydantic import AwareDatetime
from pydantic import BaseModel


class CachedResponse(BaseModel):
    """An SEC answer as the cache holds it: the body as the SEC sent it, decompressed."""

    body: bytes
    content_type: str
    fetched_at: AwareDatetime


@runtime_checkable
class ResponseCache(Protocol):
    async def get(self, key: str, /) -> CachedResponse | None:
        """None when nothing unexpired is cached under `key`. A hit counts as a use, so the
        least recently used answers go first when the cache is full.
        """
        ...

    async def put(
        self, key: str, response: CachedResponse, /, *, kind: str, ttl_seconds: float
    ) -> None: ...


@runtime_checkable
class Lease(Protocol):
    """A turn held while its request is in flight. Unless renewed, it counts as abandoned by a
    process that died a fixed time after its slot.
    """

    async def renew(self) -> None:
        """Moves the time it counts as abandoned to a full lease from now, for a long download
        that is still receiving data.
        """
        ...


@runtime_checkable
class RequestPacer(Protocol):
    """Every SEC request is sent inside `hold`, so the deployment's processes together keep to
    the SEC budget: at most so many requests a second, and so many in flight.
    """

    def hold(
        self, kind: str, /, *, lease_seconds: float | None = None
    ) -> AbstractAsyncContextManager[Lease]:
        """Waits for a turn to send a request of `kind`, such as `submissions`, and holds it
        while the request is in flight. Raises `SecBusyError` rather than wait past the
        deployment's time budget, and keeps no turn it did not use. `lease_seconds` replaces the
        usual lease, for a long download.
        """
        ...

    async def pause(self, seconds: float, /) -> None:
        """Holds every request back for `seconds`, after the SEC throttled us."""
        ...


class SecBusyError(Exception):
    """No turn to send was free within the time budget, or the SEC throttled us lately."""

    def __init__(self, retry_after_seconds: float) -> None:
        seconds = max(1, math.ceil(retry_after_seconds))
        super().__init__(
            "The SEC is busy: this server has used its share of the SEC's request limit. "
            f"Try again in about {seconds} second{'' if seconds == 1 else 's'}."
        )
        self.retry_after_seconds: float = retry_after_seconds
