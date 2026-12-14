import asyncio
import inspect
import re
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import ClassVar, Generic, TypeVar, cast
from urllib.parse import quote

import httpx2
import tenacity
from fastmcp.exceptions import ToolError
from fastmcp.utilities.openapi import HTTPRoute, parse_openapi_to_http_routes
from fastmcp.utilities.openapi.director import RequestDirector
from jsonschema_path import SchemaPath
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from mcp_openapi.lock import LockConfig
from mcp_openapi.openapi import DELIMITERS
from mcp_openapi.retry import RetryPolicy


class UpstreamError(ToolError):
    """An upstream call failed, or its body does not fit the expected model.

    `status_code` is the status of an error response, and None for any other failure.
    """

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code: int | None = status_code


class LockTimeoutError(UpstreamError):
    """The lock of the `LockConfig` was not acquired within its timeout."""


class ResponseTooLargeError(UpstreamError):
    """The response's body is longer than the client's `max_response_bytes`."""


type ResponseCheck = Callable[[object], None]
"""Looks at a parsed response and raises an `UpstreamError` for one the upstream sent as a
success but that is a failure, such as a 200 whose body is an error."""


class RequestModel(BaseModel):
    """The base of each generated request model. It rejects a field it does not have, so a
    misspelt one fails instead of going unsent."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


_T = TypeVar("_T")
# Declared invariant: the class never uses `R`, so the inferred variance would be covariant, and
# `call` would then accept the request model of any operation.
_R = TypeVar("_R", default=None)


@dataclass(frozen=True)
class Operation(Generic[_T, _R]):
    """An operationId and the type its response is parsed into. The second type argument is the
    `<Operation>Request` model the typed `call` takes. It is None for an operation written by
    hand, which only `call_untyped` calls."""

    operation_id: str
    adapter: TypeAdapter[_T]


class OperationClient:
    """Calls the operations of an OpenAPI spec and parses the JSON body into the given type.

    `retry_policy` decides which failed responses are sent again. None sends each request once.
    `lock_config` names a lock held around each attempt. None sends without one.
    `response_check` looks at every parsed response, for an upstream that reports some failures
    with a success status. None checks nothing.
    `max_response_bytes` refuses a response once its decoded body passes that many bytes.
    None reads every body whole.
    """

    def __init__(
        self,
        spec: dict[str, object],
        http: httpx2.AsyncClient,
        *,
        retry_policy: RetryPolicy | None = None,
        lock_config: LockConfig | None = None,
        response_check: ResponseCheck | None = None,
        max_response_bytes: int | None = None,
    ) -> None:
        assert max_response_bytes is None or max_response_bytes > 0, "max_response_bytes < 1"
        self._http: httpx2.AsyncClient = http
        self._max_response_bytes: int | None = max_response_bytes
        self._response_check: ResponseCheck | None = response_check
        self._retry_policy: RetryPolicy | None = retry_policy
        self._lock_config: LockConfig | None = lock_config
        self._routes: dict[str, HTTPRoute] = {
            route.operation_id: route
            for route in parse_openapi_to_http_routes(spec)
            if route.operation_id
        }
        self._director: RequestDirector = RequestDirector(
            SchemaPath.from_dict(spec), allow_path_slashes=True
        )

    @property
    def operation_ids(self) -> set[str]:
        return set(self._routes)

    async def call[T, R: BaseModel](
        self,
        operation: Operation[T, R],
        request: R,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> T:
        """Call an operation with its generated `<Operation>Request`, whose `path`, `query` and
        `body` the type check verifies. Use it for every operation the spec gets right.

        A query parameter left as None is not sent. The body sends the fields that were set, so
        one set to None is sent as null. `headers` carries what the client does not set itself.
        UpstreamError on HTTP or body problems, ValueError on a path value that is empty, `.` or
        `..`, which would send the request to another endpoint.
        """
        route = self._route(operation)
        parameters = cast(
            dict[str, dict[str, object]],
            request.model_dump(mode="json", by_alias=True, exclude_none=True, exclude={"body"}),
        )
        values = parameters.get("path", {})
        missing = set(_PATH_PARAMETER.findall(route.path)) - values.keys()
        assert not missing, f"{operation.operation_id}: no value for path {sorted(missing)}"
        unsafe = sorted(name for name, value in values.items() if str(value) in ("", ".", ".."))
        if unsafe:
            raise ValueError(f"{operation.operation_id}: path {unsafe} is empty, . or ..")
        path = _PATH_PARAMETER.sub(lambda name: _path_segment(values[name[1]]), route.path)
        body = request.model_dump(mode="json", by_alias=True, exclude_unset=True, include={"body"})
        query = cast(dict[str, _QueryValue], parameters.get("query", {}))
        built = self._http.build_request(
            route.method,
            path,
            params=_joined(query, route) or None,
            json=cast(dict[str, object], body).get("body"),
            headers=headers,
        )
        return self._checked(self._parse(operation.adapter, await self._send(built)))

    async def call_untyped[T, R](self, operation: Operation[T, R], **arguments: object) -> T:
        """Call an operation with its arguments as the spec names them, checked against the spec
        only when the call runs. Use it where the spec is wrong for the operation, so its
        `<Operation>Request` would be too.

        UpstreamError on HTTP or body problems, ValueError on arguments the spec rejects.
        """
        route = self._route(operation)
        unknown = arguments.keys() - route.parameter_map.keys()
        if unknown:
            known = sorted(route.parameter_map)
            raise ValueError(f"{operation.operation_id} has no {sorted(unknown)}, it takes {known}")
        given = {name for name, value in arguments.items() if value not in (None, "")}
        missing = set(cast(list[str], route.flat_param_schema.get("required", []))) - given
        if missing:
            raise ValueError(f"{operation.operation_id} needs {sorted(missing)}")
        built = self._director.build(route, arguments, str(self._http.base_url))
        content = built.read()
        headers = built.headers
        # The director leaves out a body no argument fills, even one the spec requires.
        body = route.request_body
        if not content and body and body.required and "application/json" in body.content_schema:
            content = b"{}"
            headers = httpx2.Headers(headers)
            headers.pop("Content-Length", None)
            headers["Content-Type"] = "application/json"
        # Built again through the client so its default headers are merged in.
        request = self._http.build_request(
            built.method,
            built.url.copy_with(query=None),
            params=built.url.params,
            headers=headers,
            content=content,
        )
        return self._checked(self._parse(operation.adapter, await self._send(request)))

    async def call_raw[T](
        self,
        method: str,
        path: str,
        adapter: TypeAdapter[T],
        *,
        params: Mapping[str, str | int | float | bool] | None = None,
        json: object = None,
        headers: Mapping[str, str] | None = None,
    ) -> T:
        """Only for endpoints the spec does not document. Use `call`, or `call_untyped`, for
        every one it does.

        Nothing checks `params` or `json` against the spec, so the upstream is the first to see
        a mistake in them. `path` is relative to the base URL, which keeps the auth on it, and
        anything else is a ValueError.
        """
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError(f"{path} is not a path")
        request = self._http.build_request(method, path, params=params, json=json, headers=headers)
        return self._checked(self._parse(adapter, await self._send(request)))

    def _checked[T](self, response: T) -> T:
        if self._response_check is not None:
            self._response_check(response)
        return response

    def _route[T, R](self, operation: Operation[T, R]) -> HTTPRoute:
        route = self._routes.get(operation.operation_id)
        assert route is not None, f"operationId {operation.operation_id} is not in the spec"
        return route

    async def _send(self, request: httpx2.Request) -> bytes:
        try:
            if self._retry_policy is None:
                return await self._attempt(request)
            retrying = self._retry_policy.retrying()
            return await retrying.copy(retry=_unless_too_large(retrying.retry))(
                self._attempt, request
            )
        except httpx2.HTTPStatusError as exc:
            url = _shown(exc.request.url)
            status = f"{exc.response.status_code} {exc.response.reason_phrase}"
            message = f"{status} for {exc.request.method} {url}"
            body = exc.response.text[:200]
            raise UpstreamError(
                f"{message}: {body}" if body else message, status_code=exc.response.status_code
            ) from exc
        except httpx2.PoolTimeout as exc:
            # The client's connection limit caps the requests in flight; this one waited too long.
            url = _shown(request.url)
            message = (
                f"No free connection to the upstream for {request.method} {url}: every "
                "connection the client allows stayed busy past its timeout. Try again shortly."
            )
            raise UpstreamError(message) from exc
        except httpx2.HTTPError as exc:
            raise UpstreamError(str(exc) or type(exc).__name__) from exc

    async def _attempt(self, request: httpx2.Request) -> bytes:
        async with AsyncExitStack() as held:
            if self._lock_config is not None:
                await self._acquire(request, held)
            if self._max_response_bytes is None:
                response = await self._http.send(request)
            else:
                response = await self._send_within(request, self._max_response_bytes)
        response.raise_for_status()
        return response.content

    async def _send_within(self, request: httpx2.Request, limit: int) -> httpx2.Response:
        """The response read within `limit` bytes. Like `send`, it runs the client's auth flow
        around the redirects, but itself, so each body the flow or a redirect reads is capped."""
        flow = (self._http.auth or httpx2.Auth()).async_auth_flow(request)
        try:
            request = await anext(flow)
            while True:
                response = await self._follow_within(request, limit)
                try:
                    request = await flow.asend(response)
                except StopAsyncIteration:
                    return response
        finally:
            await flow.aclose()

    async def _follow_within(self, request: httpx2.Request, limit: int) -> httpx2.Response:
        response = await self._http.send(request, stream=True, follow_redirects=False, auth=None)
        hops = 0
        while self._http.follow_redirects and response.next_request is not None:
            _ = await _read_within(response, limit)
            hops += 1
            if hops > self._http.max_redirects:
                raise httpx2.TooManyRedirects(
                    "Exceeded maximum allowed redirects.", request=response.next_request
                )
            response = await self._http.send(
                response.next_request, stream=True, follow_redirects=False, auth=None
            )
        return await _read_within(response, limit)

    async def _acquire(self, request: httpx2.Request, held: AsyncExitStack) -> None:
        """Only entering the lock is timed, so a slow response does not count against it."""
        config = self._lock_config
        assert config is not None, "_acquire needs a lock config"
        timeout = config.acquire_timeout_seconds
        deadline = asyncio.timeout(timeout)
        try:
            async with deadline:
                await held.enter_async_context(config.lock.hold(request))
        except TimeoutError:
            # A TimeoutError of the lock's own, such as a socket timeout, is not ours to rename.
            if not deadline.expired():
                raise
            url = _shown(request.url)
            message = f"No lock acquired within {timeout}s for {request.method} {url}"
            raise LockTimeoutError(message) from None

    def _parse[T](self, adapter: TypeAdapter[T], content: bytes) -> T:
        if not content.strip():
            try:
                return adapter.validate_python(None)
            except ValidationError as exc:
                raise UpstreamError("Unexpected response: empty body") from exc
        try:
            return adapter.validate_json(content)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'body'}: {e['msg']}" for e in exc.errors()
            )
            raise UpstreamError(f"Unexpected response: {problems}") from exc


_PATH_PARAMETER = re.compile(r"\{([^}]+)\}")


def _path_segment(value: object) -> str:
    text = str(value).lower() if isinstance(value, bool) else str(value)
    return quote(text, safe="")


# What a query parameter dumps to in JSON mode: a value, or a list of them sent repeated.
type _Scalar = str | int | float | bool | None
type _QueryValue = _Scalar | list[_Scalar]


def _joined(query: dict[str, _QueryValue], route: HTTPRoute) -> dict[str, _QueryValue]:
    """The query with each list the spec sends delimited joined into one value: `a|b`."""
    delimiters = {
        parameter.name: DELIMITERS[parameter.style]
        for parameter in route.parameters
        if parameter.location == "query"
        and parameter.style in DELIMITERS
        and parameter.explode is not True
    }
    return {
        name: delimiters[name].join(_query_text(item) for item in value)
        if name in delimiters and isinstance(value, list)
        else value
        for name, value in query.items()
    }


def _query_text(value: _Scalar) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


_UNREAD_HEADERS = frozenset({"content-encoding", "content-length", "transfer-encoding"})


async def _read_within(response: httpx2.Response, limit: int) -> httpx2.Response:
    """Read the streamed `response` up to `limit` bytes, or raise `ResponseTooLargeError`.
    Headers describing the undecoded body are dropped."""
    try:
        declared = response.headers.get("content-length", "")
        if _has_body(response) and declared.isdigit() and int(declared) > limit:
            raise _too_large(response.request, limit)
        body = bytearray()
        async for chunk in response.aiter_bytes():
            if len(body) + len(chunk) > limit:
                raise _too_large(response.request, limit)
            body += chunk
    finally:
        await response.aclose()
    return httpx2.Response(
        response.status_code,
        headers=[
            (name, value)
            for name, value in response.headers.multi_items()
            if name.lower() not in _UNREAD_HEADERS
        ],
        content=bytes(body),
        request=response.request,
        extensions=response.extensions,
    )


def _has_body(response: httpx2.Response) -> bool:
    return response.request.method != "HEAD" and response.status_code != 304


def _unless_too_large(
    policy: Callable[[tenacity.RetryCallState], object],
) -> Callable[[tenacity.RetryCallState], Awaitable[bool]]:
    """`policy`'s decision, awaited when it is a coroutine, but never to send a response past the
    cap again."""

    async def decide(state: tenacity.RetryCallState) -> bool:
        if state.outcome is not None and isinstance(
            state.outcome.exception() if state.outcome.failed else None, ResponseTooLargeError
        ):
            return False
        decision = policy(state)
        return bool(await decision if inspect.isawaitable(decision) else decision)

    return decide


def _shown(url: httpx2.URL) -> httpx2.URL:
    """The URL without the query or credentials, for a message the client may see."""
    return url.copy_with(query=None, userinfo=b"")


def _too_large(request: httpx2.Request, limit: int) -> ResponseTooLargeError:
    url = _shown(request.url)
    return ResponseTooLargeError(
        f"The response to {request.method} {url} is longer than {limit} bytes."
    )
