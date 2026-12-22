"""One bounded path and method for the request span.

`mcp_observability`'s HTTP metrics already label a request by its route template and a served
method. `OpenTelemetryMiddleware` does not: it names its span and sets `url.full` from
`scope["path"]` and `scope["method"]` exactly as the client sent them, and this service's OAuth
endpoints are on the public internet.
"""

from collections.abc import Awaitable, Callable, MutableMapping

from starlette.routing import BaseRoute, Match

__all__ = ["UNMATCHED_METHOD", "UNMATCHED_PATH", "BoundedRequestMiddleware"]


UNMATCHED_PATH = "__unmatched__"
UNMATCHED_METHOD = "__other__"

# h11 accepts any RFC 7230 token, so `method` is as client-chosen as `path`, and multiplies with it.
_SERVED_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})

type _Scope = MutableMapping[str, object]
type _Message = MutableMapping[str, object]
type _Receive = Callable[[], Awaitable[_Message]]
type _Send = Callable[[_Message], Awaitable[None]]
type _ASGIApp = Callable[[_Scope, _Receive, _Send], Awaitable[None]]


class BoundedRequestMiddleware:
    """Collapse an unrouted path and an unserved method before either reaches the request span.

    `route.matches(scope)` is the same question Starlette's own router asks, so this cannot disagree
    with it about which paths exist. This class rewrites rather than refuses, so a route somebody
    forgot to register still 404s instead of becoming an outage. A hand-written set of known paths
    in front of the router is what both failures look like.

    Mounted after `observability_http_middleware()`: the request id, the log lines and uvicorn's
    access line keep the real path, and the metrics there take the route template themselves. Also
    outside `OpenTelemetryMiddleware`, which reads the path this leaves.
    """

    def __init__(self, app: _ASGIApp) -> None:
        self._app: _ASGIApp = app

    async def __call__(self, scope: _Scope, receive: _Receive, send: _Send) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        await self._app({**scope, **self._bounded(scope)}, receive, send)

    def _bounded(self, scope: _Scope) -> dict[str, object]:
        bounded: dict[str, object] = {}
        method = scope.get("method")
        if method not in _SERVED_METHODS:
            bounded["method"] = UNMATCHED_METHOD
        if not self._routed(scope):
            # `raw_path` too, or the client's real URL stays in the scope for anything reading it.
            bounded["path"] = UNMATCHED_PATH
            bounded["raw_path"] = UNMATCHED_PATH.encode()
        return bounded

    def _routed(self, scope: _Scope) -> bool:
        """`Match.PARTIAL` counts as routed: the path exists and only the method is wrong. The
        method is bounded separately, which is what stops `BANANA /mcp` being an unbounded pair."""
        app = scope.get("app")
        routes: list[BaseRoute] = getattr(app, "routes", [])
        return any(route.matches(scope)[0] is not Match.NONE for route in routes)
