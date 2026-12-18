from collections.abc import Callable, Coroutine, Iterable, Mapping
from typing import cast

import httpx2

_TRANSPORT_HEADERS = frozenset({"host", "content-length", "content-type", "transfer-encoding"})

# The request extension `OperationClient` lists the header names a call was given in, lower case.
OWN_HEADERS = "mcp_openapi.own_headers"


def only_headers(
    allowed: frozenset[str], fixed: Mapping[str, str], *, origin: str
) -> Callable[[httpx2.Request], Coroutine[object, object, None]]:
    """An httpx request hook that drops every header not in `allowed`, then sets `fixed`.

    Transport headers are always kept. Only requests to `origin` keep the headers given to an
    `OperationClient` call and get `fixed`, so no other host, scheme or port receives them.
    """
    allowed = frozenset(name.lower() for name in allowed) | _TRANSPORT_HEADERS
    base = httpx2.URL(origin)

    async def hook(request: httpx2.Request) -> None:
        url = request.url
        to_origin = (url.scheme, url.host, url.port) == (base.scheme, base.host, base.port)
        own = cast(frozenset[str], request.extensions.get(OWN_HEADERS, frozenset()))
        kept = allowed | own if to_origin else allowed
        for name in {
            key for key in cast(Iterable[str], request.headers) if key.lower() not in kept
        }:
            del request.headers[name]
        if to_origin:
            request.headers.update(fixed)

    return hook
