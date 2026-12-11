import asyncio
import logging
import re
from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import ClassVar, Generic, Protocol, TypeVar, cast, runtime_checkable
from urllib.parse import quote

import httpx2
from fastmcp.exceptions import ToolError
from fastmcp.utilities.openapi import HTTPRoute, parse_openapi_to_http_routes
from fastmcp.utilities.openapi.director import RequestDirector
from jsonschema_path import SchemaPath
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from mcp_openapi.lock import LockConfig
from mcp_openapi.openapi import DELIMITERS
from mcp_openapi.retry import RetryPolicy

_logger = logging.getLogger(__name__)


class UpstreamError(ToolError):
    """An upstream call failed, or its body does not fit the expected model.

    `status_code` is the status of an error response, and None for any other failure.
    """

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code: int | None = status_code


class LockTimeoutError(UpstreamError):
    """The lock of the `LockConfig` was not acquired within its timeout."""


class RefusedError(UpstreamError):
    """The upstream refused an operation to the caller. Its message is the service's own, from
    `RefusalMessages`, and holds nothing of the request or the response."""

    status: ClassVar[int]

    def __init__(self, message: str, *, operation_id: str) -> None:
        super().__init__(message, status_code=self.status)
        self.operation_id: str = operation_id


class NotSignedInError(RefusedError):
    """401: the upstream did not accept the caller's sign-in. Calling again does not help."""

    status: ClassVar[int] = 401


class NotAllowedError(RefusedError):
    """403: the caller lacks the right for the operation, or may not see what it names."""

    status: ClassVar[int] = 403


class NotFoundOrHiddenError(RefusedError):
    """404: the upstream has nothing to give. Some upstreams answer the same for what the
    caller may not see, so the two cannot be told apart."""

    status: ClassVar[int] = 404


@runtime_checkable
class RefusalMessages(Protocol):
    """What the caller is told when the upstream refuses an operation, by its operationId. A
    message names what was not read and what the caller can do, and no value of the request or
    the response, which may hold keys or the data of someone the caller may not see."""

    def not_signed_in(self, operation_id: str, /) -> str: ...

    def not_allowed(self, operation_id: str, /) -> str: ...

    def not_found(self, operation_id: str, /) -> str: ...


class ReadRefusalMessages(BaseModel):
    """`RefusalMessages` from the upstream's name and what each operation reads, by operationId,
    such as `{"getOrders": "order history"}`. An operation it does not list is "this call"."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    upstream: str
    reads: Mapping[str, str] = Field(default_factory=dict)

    def not_signed_in(self, _operation_id: str, /) -> str:
        return (
            f"{self.upstream} did not accept your sign-in. Sign in again: until then, every call "
            f"to {self.upstream} fails the same way."
        )

    def not_allowed(self, operation_id: str, /) -> str:
        what = self.reads.get(operation_id)
        action = f"read the {what}" if what else "make this call"
        return (
            f"{self.upstream} did not let you {action}: your {self.upstream} user lacks the right "
            f"for it. An administrator of {self.upstream} grants it."
        )

    def not_found(self, operation_id: str, /) -> str:
        what = self.reads.get(operation_id) or "answer to this call"
        return f"{self.upstream} has no {what}, or your {self.upstream} user may not see it."


class Refusals(BaseModel):
    """Turns a 401, 403 or 404 to an operation into its `RefusedError`, with the text of
    `messages`, and logs one warning that names `service`, the operationId and the status."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    service: str
    messages: RefusalMessages


type ErrorDetail = Callable[[httpx2.Response], str | None]
"""Reads a short message from a field the upstream documents for its error responses, or None
when the response has none."""


class RedactedErrors(BaseModel):
    """An `UpstreamError` that names the operation's path template rather than the path it was
    called with, and nothing of the body sent or received. `detail` adds a short message read
    from the error response, cut at 200 characters."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    detail: ErrorDetail | None = None


def error_field(*paths: str) -> ErrorDetail:
    """An `ErrorDetail` that reads the first of `paths` that holds text in a JSON error body. A
    nested field is dotted: `error_field("detail", "error.message")`."""

    def detail(response: httpx2.Response) -> str | None:
        try:
            body = cast(object, response.json())
        except ValueError:
            return None
        for path in paths:
            value = body
            for key in path.split("."):
                value = cast(dict[str, object], value).get(key) if isinstance(value, dict) else None
            if isinstance(value, str) and value.strip():
                return value
        return None

    return detail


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
    `refusals` turns a 401, 403 or 404 to an operation into a `RefusedError`. None leaves them
    `UpstreamError`s like any other status.
    `redacted_errors` keeps the URL the operation was called with and every body out of an
    `UpstreamError`. None names the URL without its query and the start of the error body.
    """

    def __init__(
        self,
        spec: dict[str, object],
        http: httpx2.AsyncClient,
        *,
        retry_policy: RetryPolicy | None = None,
        lock_config: LockConfig | None = None,
        response_check: ResponseCheck | None = None,
        refusals: Refusals | None = None,
        redacted_errors: RedactedErrors | None = None,
    ) -> None:
        self._http: httpx2.AsyncClient = http
        self._response_check: ResponseCheck | None = response_check
        self._refusals: Refusals | None = refusals
        self._redacted_errors: RedactedErrors | None = redacted_errors
        self._retry_policy: RetryPolicy | None = retry_policy
        self._lock_config: LockConfig | None = lock_config
        self._routes: dict[str, HTTPRoute] = {
            route.operation_id: route
            for route in parse_openapi_to_http_routes(spec)
            if route.operation_id
        }
        self._director: RequestDirector = RequestDirector(SchemaPath.from_dict(spec))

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
        sent = await self._send(built, template=route.path, operation_id=operation.operation_id)
        return self._checked(self._parse(operation.adapter, sent))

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
        sent = await self._send(request, template=route.path, operation_id=operation.operation_id)
        return self._checked(self._parse(operation.adapter, sent))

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

    async def _send(
        self,
        request: httpx2.Request,
        *,
        template: str | None = None,
        operation_id: str | None = None,
    ) -> bytes:
        try:
            if self._retry_policy is None:
                return await self._attempt(request, template)
            return await self._retry_policy.retrying()(self._attempt, request, template)
        except httpx2.HTTPStatusError as exc:
            response = exc.response
            refused = self._refused(response.status_code, operation_id)
            if refused is not None:
                # Without the error it replaces, whose message and cause carry the URL and body.
                raise refused from None
            status = f"{response.status_code} {response.reason_phrase}"
            message = f"{status} for {self._named(exc.request, template)}"
            detail = self._detail(response)
            raise UpstreamError(
                f"{message}: {detail}" if detail else message, status_code=response.status_code
            ) from exc
        except httpx2.PoolTimeout as exc:
            # The client's connection limit caps the requests in flight; this one waited too long.
            message = (
                f"No free connection to the upstream for {self._named(request, template)}: every "
                "connection the client allows stayed busy past its timeout. Try again shortly."
            )
            raise UpstreamError(message) from exc
        except httpx2.HTTPError as exc:
            if self._redacted_errors is not None:
                message = f"{type(exc).__name__} for {self._named(request, template)}"
                raise UpstreamError(message) from exc
            raise UpstreamError(str(exc) or type(exc).__name__) from exc

    def _named(self, request: httpx2.Request, template: str | None) -> str:
        """The request as an error names it: its method and URL without the query, or with
        `redacted_errors` its method and path template, which hold no value of the call."""
        if self._redacted_errors is None:
            return f"{request.method} {request.url.copy_with(query=None)}"
        return f"{request.method} {template}" if template else request.method

    def _detail(self, response: httpx2.Response) -> str:
        if self._redacted_errors is None:
            return response.text[:200]
        read = self._redacted_errors.detail
        text = read(response) if read is not None else None
        return " ".join(text.split())[:200] if text else ""

    def _refused(self, status: int, operation_id: str | None) -> RefusedError | None:
        if self._refusals is None or operation_id is None:
            return None
        messages = self._refusals.messages
        refused: RefusedError
        match status:
            case NotSignedInError.status:
                refused = NotSignedInError(
                    messages.not_signed_in(operation_id), operation_id=operation_id
                )
            case NotAllowedError.status:
                refused = NotAllowedError(
                    messages.not_allowed(operation_id), operation_id=operation_id
                )
            case NotFoundOrHiddenError.status:
                refused = NotFoundOrHiddenError(
                    messages.not_found(operation_id), operation_id=operation_id
                )
            case _:
                return None
        _logger.warning(
            "The upstream refused an operation to the caller",
            extra={
                "service": self._refusals.service,
                "operation_id": operation_id,
                "status": status,
            },
        )
        return refused

    async def _attempt(self, request: httpx2.Request, template: str | None) -> bytes:
        async with AsyncExitStack() as held:
            if self._lock_config is not None:
                await self._acquire(request, template, held)
            response = await self._http.send(request)
        response.raise_for_status()
        return response.content

    async def _acquire(
        self, request: httpx2.Request, template: str | None, held: AsyncExitStack
    ) -> None:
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
            message = f"No lock acquired within {timeout}s for {self._named(request, template)}"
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
