from typing import cast

from starlette.types import Receive


async def capped_body(receive: Receive, max_bytes: int) -> bytes | None:
    """The request's body, or None once it passes `max_bytes`."""
    chunks: list[bytes] = []
    size = 0
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return b"".join(chunks)
        chunk = cast(bytes, message.get("body", b""))
        size += len(chunk)
        if size > max_bytes:
            return None
        chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks)
