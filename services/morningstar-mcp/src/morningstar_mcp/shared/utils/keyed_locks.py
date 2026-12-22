import asyncio
from weakref import WeakValueDictionary


class KeyedLocks:
    """One `asyncio.Lock` per key, for work on one user or username that must not run twice at
    once in this process. A lock is kept only while something holds it or waits on it.
    """

    def __init__(self) -> None:
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def __call__(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock
