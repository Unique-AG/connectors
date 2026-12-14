import asyncio
import gzip
import json
import re
import subprocess
import sys
from collections.abc import AsyncGenerator, Callable, Coroutine, Generator, Mapping
from contextlib import asynccontextmanager
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import cast, override

import httpx2
import pytest
import tenacity
from fastmcp import FastMCP
from fastmcp.server.providers.openapi import MCPType
from fastmcp.tools import Tool
from pydantic import BaseModel, TypeAdapter, ValidationError

from mcp_openapi.cli import main
from mcp_openapi.codegen import (
    generate_operations,
    generate_request_models,
    generate_response_models,
)
from mcp_openapi.headers import only_headers
from mcp_openapi.lock import LockConfig, RequestLock
from mcp_openapi.openapi import load_spec, mcp_name, route_map, set_tool_hints
from mcp_openapi.retry import RetryAfterPolicy, RetryPolicy
from mcp_openapi.upstream import (
    LockTimeoutError,
    Operation,
    OperationClient,
    ResponseTooLargeError,
    UpstreamError,
)
from mcp_openapi.vendoring import refresh_spec


class Row(BaseModel):
    value: int


ROWS = TypeAdapter(list[Row])
OBJECT = TypeAdapter(dict[str, object])

SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /things:
    get:
      operationId: getThings
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: array, items: {$ref: "#/components/schemas/Thing"}}
  /things/{name}:
    post:
      operationId: postThing
      parameters:
        - {name: name, in: path, required: true, schema: {type: string}}
        - {name: dry, in: query, schema: {type: boolean}}
        - {name: X-Trace, in: header, schema: {type: string}}
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [label]
              properties: {label: {type: string}, qty: {type: integer}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema:
                type: object
                properties: {ok: {type: boolean}, other: {type: string}}
    patch:
      operationId: patchThing
      parameters:
        - {name: name, in: path, required: true, schema: {type: string}}
      requestBody:
        required: true
        content:
          application/json:
            schema: {type: object, properties: {note: {type: string}}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object}
    get:
      operationId: getThing
      parameters:
        - {name: name, in: path, required: true, schema: {type: string}}
        - {name: since, in: query, schema: {type: string}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Thing"}
components:
  schemas:
    Thing:
      type: object
      properties:
        name: {type: string, maxLength: 5, description: The name.}
        secret: {type: string}
        qty: {type: integer, minimum: 0, maximum: 10}
"""


POST_THING_FIELDS = "                properties: {ok: {type: boolean}, other: {type: string}}\n"


def api(handler: Callable[[httpx2.Request], httpx2.Response]) -> OperationClient:
    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        headers={"Authorization": "Token k"},
        transport=httpx2.MockTransport(handler),
    )
    return OperationClient(load_spec(SPEC), http)


def get_things(body: object, status: int = 200) -> list[Row]:
    client = api(lambda _: httpx2.Response(status, json=body))
    return asyncio.run(client.call_untyped(Operation("getThings", ROWS)))


def test_operation_ids_lists_the_operations_of_the_spec() -> None:
    assert api(lambda _: httpx2.Response(200)).operation_ids == {
        "getThings",
        "getThing",
        "postThing",
        "patchThing",
    }


def test_call_untyped_parses_the_body_as_the_adapter_type() -> None:
    assert get_things([{"value": 1}, {"value": 2}]) == [Row(value=1), Row(value=2)]


def test_call_untyped_names_the_field_that_does_not_fit() -> None:
    with pytest.raises(UpstreamError, match=r"Unexpected response: 1\.value: "):
        get_things([{"value": 1}, {"value": "x"}])


def test_call_untyped_builds_the_request_from_the_spec() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"value": 1})

    asyncio.run(
        api(handler).call_untyped(
            Operation("getThing", TypeAdapter(Row)), name="a/b", since="2026-01-02"
        )
    )
    request = seen[0]
    assert (request.method, request.url.raw_path) == (
        "GET",
        b"/things/a%2Fb?since=2026-01-02",
    )
    assert request.headers["authorization"] == "Token k"


def test_call_untyped_sends_the_length_of_the_empty_body_it_adds() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={})

    asyncio.run(api(handler).call_untyped(Operation("patchThing", OBJECT), name="a"))

    assert (seen[0].content, seen[0].headers["content-length"]) == (b"{}", "2")


def test_only_listed_headers_leave_and_fixed_ones_are_set() -> None:
    request = httpx2.Request(
        "GET",
        "https://upstream.example/",
        headers={
            "Authorization": "Bearer caller",
            "X-Forwarded-For": "203.0.113.9",
            "Accept": "*/*",
        },
    )
    asyncio.run(
        only_headers(
            frozenset({"accept"}), {"Authorization": "Token k"}, origin="https://upstream.example"
        )(request)
    )
    assert request.headers["authorization"] == "Token k"
    assert request.headers["accept"] == "*/*"
    assert "x-forwarded-for" not in request.headers


def test_call_untyped_error_does_not_include_the_query_string() -> None:
    client = api(lambda _: httpx2.Response(404))
    with pytest.raises(UpstreamError) as error:
        asyncio.run(
            client.call_untyped(Operation("getThing", TypeAdapter(Row)), name="a", since="SECRET")
        )
    assert str(error.value) == "404 Not Found for GET https://upstream.example/things/a"


def test_call_untyped_error_includes_the_start_of_the_response_body() -> None:
    client = api(lambda _: httpx2.Response(404, text='{"detail":"Not found."}'))
    with pytest.raises(UpstreamError, match=r'404 Not Found for GET .*: \{"detail":"Not found."\}'):
        asyncio.run(client.call_untyped(Operation("getThings", ROWS)))


def test_call_untyped_reads_an_empty_body_as_none_when_the_type_allows_it() -> None:
    client = api(lambda _: httpx2.Response(204))
    result = asyncio.run(client.call_untyped(Operation("getThings", TypeAdapter(list[Row] | None))))
    assert result is None


def test_call_untyped_rejects_an_empty_body_when_the_type_needs_json() -> None:
    client = api(lambda _: httpx2.Response(204))
    with pytest.raises(UpstreamError, match="Unexpected response: empty body"):
        asyncio.run(client.call_untyped(Operation("getThings", ROWS)))


def test_call_untyped_names_the_body_when_it_is_not_json() -> None:
    client = api(lambda _: httpx2.Response(200, content=b"<html>"))
    with pytest.raises(UpstreamError, match="Unexpected response: body: Invalid JSON"):
        asyncio.run(client.call_untyped(Operation("getThings", ROWS)))


def test_call_untyped_error_carries_the_status_of_an_error_response() -> None:
    with pytest.raises(UpstreamError) as error:
        get_things({"detail": "Not found."}, status=404)
    assert error.value.status_code == 404


def test_call_untyped_error_carries_no_status_when_the_body_does_not_fit() -> None:
    with pytest.raises(UpstreamError) as error:
        get_things([{"value": "x"}])
    assert error.value.status_code is None


def test_call_untyped_error_carries_no_status_when_the_upstream_does_not_answer() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    with pytest.raises(UpstreamError) as error:
        asyncio.run(api(refuse).call_untyped(Operation("getThings", ROWS)))
    assert error.value.status_code is None


def test_call_untyped_rejects_an_operation_that_is_not_in_the_spec() -> None:
    client = api(lambda _: httpx2.Response(200, json=[]))
    with pytest.raises(AssertionError, match="operationId getMissing is not in the spec"):
        asyncio.run(client.call_untyped(Operation("getMissing", ROWS)))


def test_call_untyped_sends_path_query_header_and_body_arguments_where_the_spec_puts_them() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={})

    arguments = {"name": "a/b", "dry": True, "X-Trace": "t1", "label": "x", "qty": 3}
    asyncio.run(api(handler).call_untyped(Operation("postThing", OBJECT), **arguments))
    request = seen[0]
    assert (request.method, request.url.raw_path) == ("POST", b"/things/a%2Fb?dry=true")
    assert request.headers["x-trace"] == "t1"
    assert request.headers["content-type"] == "application/json"
    assert json.loads(request.content) == {"label": "x", "qty": 3}
    assert request.headers["authorization"] == "Token k"


def test_call_untyped_sends_an_empty_object_for_a_required_body_no_arg_fills() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={})

    asyncio.run(api(handler).call_untyped(Operation("patchThing", OBJECT), name="a"))
    assert seen[0].headers["content-type"] == "application/json"
    assert json.loads(seen[0].content) == {}


def test_call_untyped_sends_no_body_when_the_spec_has_none() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"name": "a"})

    asyncio.run(api(handler).call_untyped(Operation("getThing", OBJECT), name="a"))
    assert seen[0].content == b""
    assert "content-type" not in seen[0].headers


def test_call_untyped_rejects_an_argument_the_spec_does_not_know() -> None:
    client = api(lambda _: httpx2.Response(200, json={"value": 1}))
    operation = Operation("getThing", TypeAdapter(Row))
    with pytest.raises(
        ValueError, match=r"getThing has no \['sinc'\], it takes \['name', 'since'\]"
    ):
        asyncio.run(client.call_untyped(operation, name="a", sinc="2026-01-02"))


@pytest.mark.parametrize(
    ("arguments", "missing"),
    [
        ({"label": "x"}, "['name']"),
        ({"name": "a"}, "['label']"),
        ({"name": "a", "label": None}, "['label']"),
        ({"name": "", "label": "x"}, "['name']"),
    ],
)
def test_call_untyped_rejects_a_required_argument_that_is_missing(
    arguments: dict[str, object], missing: str
) -> None:
    client = api(lambda _: httpx2.Response(200, json={}))
    with pytest.raises(ValueError, match=rf"postThing needs {re.escape(missing)}"):
        asyncio.run(client.call_untyped(Operation("postThing", OBJECT), **arguments))


def test_call_raw_sends_the_request_through_the_client_and_parses_the_body() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"value": 1})

    row = asyncio.run(
        api(handler).call_raw(
            "POST", "/hidden", TypeAdapter(Row), params={"dry": True}, json={"label": "x"}
        )
    )
    assert row == Row(value=1)
    request = seen[0]
    assert (request.method, request.url.raw_path) == ("POST", b"/hidden?dry=true")
    assert json.loads(request.content) == {"label": "x"}
    assert request.headers["authorization"] == "Token k"


def test_call_raw_names_the_field_that_does_not_fit() -> None:
    client = api(lambda _: httpx2.Response(200, json={"value": "x"}))
    with pytest.raises(UpstreamError, match=r"Unexpected response: value: "):
        asyncio.run(client.call_raw("GET", "/hidden", TypeAdapter(Row)))


@pytest.mark.parametrize("path", ["https://other.example/x", "//other.example/x", "hidden"])
def test_call_raw_rejects_anything_but_a_path(path: str) -> None:
    client = api(lambda _: httpx2.Response(200, json={"value": 1}))
    with pytest.raises(ValueError, match="is not a path"):
        asyncio.run(client.call_raw("GET", path, TypeAdapter(Row)))


def reject_zero(response: object) -> None:
    """Fails a 200 whose rows hold a 0, the way an upstream with an error body would."""
    if isinstance(response, list) and Row(value=0) in response:
        raise UpstreamError("The upstream answered with an error body")


class GetThingsRequest(BaseModel):
    """`getThings` takes no parameters."""


GET_THINGS = Operation[list[Row], GetThingsRequest]("getThings", ROWS)


def checked_api(body: object) -> OperationClient:
    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        transport=httpx2.MockTransport(lambda _: httpx2.Response(200, json=body)),
    )
    return OperationClient(load_spec(SPEC), http, response_check=reject_zero)


def test_the_client_checks_every_response_it_parses() -> None:
    client = checked_api([{"value": 0}])
    with pytest.raises(UpstreamError, match="error body"):
        asyncio.run(client.call(GET_THINGS, GetThingsRequest()))
    with pytest.raises(UpstreamError, match="error body"):
        asyncio.run(client.call_untyped(Operation("getThings", ROWS)))
    with pytest.raises(UpstreamError, match="error body"):
        asyncio.run(client.call_raw("GET", "/hidden", ROWS))


def test_a_response_the_check_accepts_is_returned() -> None:
    client = checked_api([{"value": 1}])
    assert asyncio.run(client.call_raw("GET", "/hidden", ROWS)) == [Row(value=1)]


RETRY_AFTER = RetryAfterPolicy()


def replay(
    responses: list[httpx2.Response], retry_policy: RetryPolicy | None = RETRY_AFTER
) -> tuple[list[Row] | UpstreamError, int]:
    """Answers each request with the next response, and returns the result and the count."""
    remaining = iter(responses)
    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        transport=httpx2.MockTransport(lambda _: next(remaining)),
    )
    client = OperationClient(load_spec(SPEC), http, retry_policy=retry_policy)
    try:
        result: list[Row] | UpstreamError = asyncio.run(
            client.call_untyped(Operation("getThings", ROWS))
        )
    except UpstreamError as error:
        result = error
    return result, len(responses) - len(list(remaining))


def rate_limited(retry_after: str | None = None) -> httpx2.Response:
    return httpx2.Response(429, headers={"Retry-After": retry_after} if retry_after else None)


def ok() -> httpx2.Response:
    return httpx2.Response(200, json=[{"value": 1}])


NO_BACKOFF = RetryAfterPolicy(max_attempts=3, backoff=tenacity.wait_none())


@pytest.mark.parametrize("status", [429, 503])
def test_default_policy_retries_after_the_delay_retry_after_asks_for(status: int) -> None:
    responses = [httpx2.Response(status, headers={"Retry-After": "0"}), ok()]
    assert replay(responses) == ([Row(value=1)], 2)


def test_default_policy_reads_retry_after_as_an_http_date() -> None:
    assert replay([rate_limited("Wed, 21 Oct 2015 07:28:00 GMT"), ok()]) == ([Row(value=1)], 2)


@pytest.mark.parametrize("retry_after", ["31", "Fri, 01 Jan 9999 00:00:00 GMT"])
def test_default_policy_gives_up_when_retry_after_asks_for_more_than_the_ceiling(
    retry_after: str,
) -> None:
    result, sent = replay([rate_limited(retry_after), ok()])
    assert sent == 1
    assert str(result).startswith("429 Too Many Requests for GET")


def test_policy_falls_back_to_backoff_without_retry_after_and_stops_after_max_attempts() -> None:
    result, sent = replay([rate_limited(), rate_limited(), rate_limited(), ok()], NO_BACKOFF)
    assert sent == 3
    assert isinstance(result, UpstreamError)


def test_policy_caps_backoff_at_the_ceiling() -> None:
    policy = RetryAfterPolicy(max_wait_seconds=0, backoff=tenacity.wait_fixed(3600))
    assert replay([rate_limited("not a date"), ok()], policy) == ([Row(value=1)], 2)


def test_policy_does_not_retry_a_status_it_does_not_list() -> None:
    result, sent = replay([httpx2.Response(500), ok()], NO_BACKOFF)
    assert sent == 1
    assert str(result) == "500 Internal Server Error for GET https://upstream.example/things"


def replay_write(method: str, responses: list[httpx2.Response]) -> tuple[Row | UpstreamError, int]:
    """`replay` for a request that writes."""
    remaining = iter(responses)
    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        transport=httpx2.MockTransport(lambda _: next(remaining)),
    )
    client = OperationClient(load_spec(SPEC), http, retry_policy=NO_BACKOFF)
    try:
        result: Row | UpstreamError = asyncio.run(
            client.call_raw(method, "/hidden", TypeAdapter(Row), json={"label": "x"})
        )
    except UpstreamError as error:
        result = error
    return result, len(responses) - len(list(remaining))


@pytest.mark.parametrize("method", ["POST", "PATCH", "PUT", "DELETE"])
def test_policy_sends_a_rate_limited_write_again(method: str) -> None:
    assert replay_write(method, [rate_limited(), httpx2.Response(200, json={"value": 1})]) == (
        Row(value=1),
        2,
    )


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_policy_sends_an_idempotent_write_again_on_a_503(method: str) -> None:
    responses = [httpx2.Response(503), httpx2.Response(200, json={"value": 1})]
    assert replay_write(method, responses) == (Row(value=1), 2)


@pytest.mark.parametrize("method", ["POST", "PATCH"])
def test_policy_does_not_send_a_non_idempotent_write_again_on_a_503(method: str) -> None:
    result, sent = replay_write(
        method, [httpx2.Response(503), httpx2.Response(200, json={"value": 1})]
    )
    assert sent == 1
    assert str(result) == f"503 Service Unavailable for {method} https://upstream.example/hidden"


def test_no_policy_sends_a_request_once() -> None:
    result, sent = replay([rate_limited("0"), ok()], retry_policy=None)
    assert sent == 1
    assert isinstance(result, UpstreamError)


class EndlessBody(httpx2.AsyncByteStream):
    """A body that never ends, as an upstream that keeps sending could send."""

    @override
    async def __aiter__(self) -> AsyncGenerator[bytes]:
        while True:
            yield b"[" + b'{"value": 1},' * 100


CAP = 64


def capped(
    responses: list[httpx2.Response], retry_policy: RetryPolicy | None = None
) -> tuple[list[Row] | UpstreamError, int]:
    """`replay` through a client that reads at most `CAP` bytes of a body."""
    remaining = iter(responses)
    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        transport=httpx2.MockTransport(lambda _: next(remaining)),
    )
    client = OperationClient(
        load_spec(SPEC), http, retry_policy=retry_policy, max_response_bytes=CAP
    )
    try:
        result: list[Row] | UpstreamError = asyncio.run(
            client.call_untyped(Operation("getThings", ROWS))
        )
    except UpstreamError as error:
        result = error
    return result, len(responses) - len(list(remaining))


TOO_LARGE = f"The response to GET https://upstream.example/things is longer than {CAP} bytes."


def test_a_body_that_passes_the_cap_is_refused_while_it_is_read() -> None:
    result, _ = capped([httpx2.Response(200, stream=EndlessBody())])

    assert isinstance(result, ResponseTooLargeError)
    assert str(result) == TOO_LARGE
    assert result.status_code is None


def test_a_body_declared_longer_than_the_cap_is_refused_before_it_is_read() -> None:
    result, _ = capped(
        [httpx2.Response(200, headers={"Content-Length": "1000000"}, stream=EndlessBody())]
    )

    assert isinstance(result, ResponseTooLargeError)
    assert str(result) == TOO_LARGE


def test_a_head_response_declaring_a_length_past_the_cap_is_not_refused() -> None:
    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        transport=httpx2.MockTransport(
            lambda _: httpx2.Response(200, headers={"Content-Length": "1000000"})
        ),
    )
    client = OperationClient(load_spec(SPEC), http, max_response_bytes=CAP)

    result = asyncio.run(client.call_raw("HEAD", "/things", TypeAdapter(None)))

    assert result is None


def test_the_cap_counts_a_compressed_body_as_decoded() -> None:
    body = gzip.compress(json.dumps([{"value": 1}] * 100).encode())
    assert len(body) < CAP

    result, _ = capped([httpx2.Response(200, headers={"Content-Encoding": "gzip"}, content=body)])

    assert isinstance(result, ResponseTooLargeError)


def test_a_body_within_the_cap_is_parsed() -> None:
    body = gzip.compress(json.dumps([{"value": 1}]).encode())

    result, _ = capped([httpx2.Response(200, headers={"Content-Encoding": "gzip"}, content=body)])

    assert result == [Row(value=1)]


def test_an_error_response_within_the_cap_keeps_its_status_and_the_start_of_its_body() -> None:
    result, _ = capped([httpx2.Response(404, text="no such thing")])

    assert isinstance(result, UpstreamError)
    assert result.status_code == 404
    assert str(result) == "404 Not Found for GET https://upstream.example/things: no such thing"


def test_a_capped_client_still_waits_as_retry_after_asks() -> None:
    result, sent = capped([rate_limited("0"), ok()], retry_policy=NO_BACKOFF)

    assert result == [Row(value=1)]
    assert sent == 2


def test_a_response_that_passes_the_cap_is_not_sent_again() -> None:
    result, sent = capped(
        [httpx2.Response(503, stream=EndlessBody()), ok()], retry_policy=NO_BACKOFF
    )

    assert isinstance(result, ResponseTooLargeError)
    assert sent == 1


class RetryAnything:
    """A `RetryPolicy` that sends again after any failure, as a service could write one."""

    def retrying(self) -> tenacity.AsyncRetrying:
        return tenacity.AsyncRetrying(
            stop=tenacity.stop_after_attempt(3), wait=tenacity.wait_none(), reraise=True
        )


def test_a_response_that_passes_the_cap_is_not_sent_again_by_any_policy() -> None:
    result, sent = capped(
        [httpx2.Response(200, stream=EndlessBody()), ok(), ok()], retry_policy=RetryAnything()
    )

    assert isinstance(result, ResponseTooLargeError)
    assert sent == 1


def test_a_capped_client_keeps_a_policy_that_sends_again_after_other_failures() -> None:
    result, sent = capped([httpx2.Response(500), ok()], retry_policy=RetryAnything())

    assert result == [Row(value=1)]
    assert sent == 2


def empty(body: bytes) -> bool:
    return body == b"[]"


class RetryEmpty:
    """A `RetryPolicy` that sends again while the upstream answers an empty list."""

    def retrying(self) -> tenacity.AsyncRetrying:
        return tenacity.AsyncRetrying(
            retry=tenacity.retry_if_result(empty),
            stop=tenacity.stop_after_attempt(3),
            wait=tenacity.wait_none(),
        )


def test_a_policy_that_sends_again_on_a_result_still_sees_the_result() -> None:
    result, sent = capped([httpx2.Response(200, json=[]), ok()], retry_policy=RetryEmpty())

    assert result == [Row(value=1)]
    assert sent == 2


class RetryNever:
    """A `RetryPolicy` whose predicate is a coroutine that never sends again."""

    def retrying(self) -> tenacity.AsyncRetrying:
        async def never(_: tenacity.RetryCallState) -> bool:
            return False

        return tenacity.AsyncRetrying(
            retry=never, stop=tenacity.stop_after_attempt(3), wait=tenacity.wait_none()
        )


def test_a_policy_with_an_asynchronous_predicate_is_awaited() -> None:
    result, sent = capped([httpx2.Response(500), ok()], retry_policy=RetryNever())

    assert isinstance(result, UpstreamError)
    assert result.status_code == 500
    assert sent == 1


def test_a_refusal_names_the_url_without_its_credentials() -> None:
    http = httpx2.AsyncClient(
        base_url="https://user:secret@upstream.example",
        transport=httpx2.MockTransport(lambda _: httpx2.Response(200, stream=EndlessBody())),
    )
    client = OperationClient(load_spec(SPEC), http, max_response_bytes=CAP)

    with pytest.raises(ResponseTooLargeError) as raised:
        asyncio.run(client.call_untyped(Operation("getThings", ROWS)))

    assert str(raised.value) == TOO_LARGE


class Challenged(httpx2.Auth):
    """Sends a request without credentials, and again with them once the upstream asks."""

    @override
    def auth_flow(self, request: httpx2.Request) -> Generator[httpx2.Request, httpx2.Response]:
        response = yield request
        if response.status_code == 401:
            request.headers["Authorization"] = "Token renewed"
            yield request


def challenged(challenge: httpx2.Response) -> tuple[list[Row] | UpstreamError, list[str | None]]:
    """A call through a capped client whose auth flow answers `challenge` before it gets rows."""
    seen: list[str | None] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.headers.get("authorization"))
        return ok() if request.headers.get("authorization") else challenge

    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        auth=Challenged(),
        transport=httpx2.MockTransport(handler),
    )
    client = OperationClient(load_spec(SPEC), http, max_response_bytes=CAP)
    try:
        result: list[Row] | UpstreamError = asyncio.run(
            client.call_untyped(Operation("getThings", ROWS))
        )
    except UpstreamError as error:
        result = error
    return result, seen


def test_a_capped_client_answers_an_auth_challenge_within_the_cap() -> None:
    result, seen = challenged(httpx2.Response(401, text="sign in"))

    assert result == [Row(value=1)]
    assert seen == [None, "Token renewed"]


def test_an_auth_challenge_whose_body_passes_the_cap_is_refused() -> None:
    result, seen = challenged(httpx2.Response(401, stream=EndlessBody()))

    assert isinstance(result, ResponseTooLargeError)
    assert seen == [None]


def following(
    handler: Callable[[httpx2.Request], httpx2.Response], max_redirects: int = 20
) -> list[Row] | UpstreamError:
    """A call through a capped client that follows redirects and sends `Authorization`."""
    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        headers={"Authorization": "Token k"},
        follow_redirects=True,
        max_redirects=max_redirects,
        transport=httpx2.MockTransport(handler),
    )
    client = OperationClient(load_spec(SPEC), http, max_response_bytes=CAP)
    try:
        return asyncio.run(client.call_untyped(Operation("getThings", ROWS)))
    except UpstreamError as error:
        return error


def test_a_redirect_whose_body_passes_the_cap_is_refused() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/things":
            return httpx2.Response(302, headers={"Location": "/elsewhere"}, stream=EndlessBody())
        return ok()

    result = following(handler)

    assert isinstance(result, ResponseTooLargeError)
    assert str(result) == TOO_LARGE


def test_a_capped_client_follows_redirects_and_keeps_authorization_to_its_origin() -> None:
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append((str(request.url), request.headers.get("authorization")))
        if request.url.path == "/things":
            return httpx2.Response(302, headers={"Location": "/moved"}, text="moved")
        if request.url.path == "/moved":
            return httpx2.Response(302, headers={"Location": "https://other.example/x"})
        return ok()

    result = following(handler)

    assert result == [Row(value=1)]
    assert seen == [
        ("https://upstream.example/things", "Token k"),
        ("https://upstream.example/moved", "Token k"),
        ("https://other.example/x", None),
    ]


def test_a_capped_client_stops_after_the_redirects_its_client_allows() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302, headers={"Location": f"{request.url.path}/next"})

    result = following(handler, max_redirects=2)

    assert isinstance(result, UpstreamError)
    assert not isinstance(result, ResponseTooLargeError)


class SemaphoreLock:
    """A `RequestLock` over an `asyncio.Semaphore`, as a service could write one."""

    def __init__(self, limit: int) -> None:
        self._semaphore: asyncio.Semaphore = asyncio.Semaphore(limit)

    @asynccontextmanager
    async def hold(self, _request: httpx2.Request) -> AsyncGenerator[None]:
        async with self._semaphore:
            yield


class RecordingLock:
    def __init__(self) -> None:
        self.held: list[tuple[str, bytes, str | None]] = []

    @asynccontextmanager
    async def hold(self, request: httpx2.Request) -> AsyncGenerator[None]:
        authorization = request.headers.get("authorization")
        self.held.append((request.method, request.url.raw_path, authorization))
        yield


def locked_api(
    handler: Callable[[httpx2.Request], Coroutine[None, None, httpx2.Response]],
    lock: RequestLock,
    acquire_timeout_seconds: float = 30,
) -> OperationClient:
    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        headers={"Authorization": "Token k"},
        transport=httpx2.MockTransport(handler),
    )
    lock_config = LockConfig(lock=lock, acquire_timeout_seconds=acquire_timeout_seconds)
    return OperationClient(load_spec(SPEC), http, retry_policy=RETRY_AFTER, lock_config=lock_config)


async def answer_ok(_: httpx2.Request) -> httpx2.Response:
    return ok()


def test_the_lock_is_held_while_the_request_is_in_flight() -> None:
    in_flight: list[int] = [0]
    peak: list[int] = [0]

    async def handler(_: httpx2.Request) -> httpx2.Response:
        in_flight[0] += 1
        peak[0] = max(peak[0], in_flight[0])
        await asyncio.sleep(0.01)
        in_flight[0] -= 1
        return ok()

    async def run() -> None:
        client = locked_api(handler, SemaphoreLock(2))
        await asyncio.gather(*(client.call_untyped(Operation("getThings", ROWS)) for _ in range(5)))

    asyncio.run(run())
    assert peak[0] == 2


def test_a_request_fails_when_the_lock_is_not_acquired_in_time() -> None:
    async def run() -> None:
        started, release = asyncio.Event(), asyncio.Event()

        async def handler(_: httpx2.Request) -> httpx2.Response:
            started.set()
            await release.wait()
            return ok()

        client = locked_api(handler, SemaphoreLock(1), acquire_timeout_seconds=0.01)
        first = asyncio.create_task(client.call_untyped(Operation("getThings", ROWS)))
        await started.wait()
        with pytest.raises(
            LockTimeoutError,
            match=r"No lock acquired within 0\.01s for GET https://upstream\.example/things$",
        ):
            await client.call_untyped(Operation("getThings", ROWS))
        release.set()
        assert await first == [Row(value=1)]

    asyncio.run(run())


def test_the_lock_is_released_after_a_failed_request() -> None:
    responses = iter([httpx2.Response(500), ok()])

    async def handler(_: httpx2.Request) -> httpx2.Response:
        return next(responses)

    async def run() -> list[Row]:
        client = locked_api(handler, SemaphoreLock(1), acquire_timeout_seconds=0.01)
        with pytest.raises(UpstreamError):
            await client.call_untyped(Operation("getThings", ROWS))
        return await client.call_untyped(Operation("getThings", ROWS))

    assert asyncio.run(run()) == [Row(value=1)]


def test_the_lock_is_held_per_attempt_with_the_request() -> None:
    responses = iter([rate_limited("0"), httpx2.Response(200, json={"value": 1})])

    async def handler(_: httpx2.Request) -> httpx2.Response:
        return next(responses)

    lock = RecordingLock()
    client = locked_api(handler, lock, acquire_timeout_seconds=5)
    asyncio.run(
        client.call_untyped(Operation("getThing", TypeAdapter(Row)), name="a", since="2026-01-02")
    )
    attempt = ("GET", b"/things/a?since=2026-01-02", "Token k")
    assert lock.held == [attempt, attempt]


def test_call_raw_holds_the_lock_with_its_request() -> None:
    lock = RecordingLock()
    client = locked_api(answer_ok, lock)
    asyncio.run(client.call_raw("POST", "/hidden", ROWS, params={"dry": True}))
    assert lock.held == [("POST", b"/hidden?dry=true", "Token k")]


def test_only_acquiring_the_lock_counts_against_the_timeout() -> None:
    async def slow(_: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(0.05)
        return ok()

    client = locked_api(slow, SemaphoreLock(1), acquire_timeout_seconds=0.01)
    assert asyncio.run(client.call_untyped(Operation("getThings", ROWS))) == [Row(value=1)]


def test_a_timeout_error_of_the_lock_itself_is_not_reported_as_a_lock_timeout() -> None:
    class BrokenLock:
        def hold(self, _request: httpx2.Request) -> BrokenLock:
            return self

        async def __aenter__(self) -> None:
            raise TimeoutError("socket timed out")

        async def __aexit__(self, *_: object) -> None:
            return None

    client = locked_api(answer_ok, BrokenLock())
    with pytest.raises(TimeoutError, match="socket timed out") as error:
        asyncio.run(client.call_untyped(Operation("getThings", ROWS)))
    assert not isinstance(error.value, LockTimeoutError)


def test_lock_config_rejects_something_that_is_not_a_lock() -> None:
    with pytest.raises(ValidationError, match="Input should be an instance of RequestLock"):
        LockConfig.model_validate({"lock": object(), "acquire_timeout_seconds": 1})


def redirected_authorization(
    location: str, origin: str = "https://upstream.example"
) -> list[tuple[str, str | None]]:
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append((str(request.url), request.headers.get("authorization")))
        if len(seen) == 1:
            return httpx2.Response(301, headers={"location": location})
        return httpx2.Response(200, json=[])

    hook = only_headers(frozenset({"host"}), {"Authorization": "Token k"}, origin=origin)

    async def run() -> None:
        async with httpx2.AsyncClient(
            follow_redirects=True,
            transport=httpx2.MockTransport(handler),
            event_hooks={"request": [hook]},
        ) as client:
            await client.get("https://upstream.example/start")

    asyncio.run(run())
    return seen


@pytest.mark.parametrize(
    "location",
    ["https://other.example/x", "http://upstream.example/x", "https://upstream.example:8443/x"],
)
def test_authorization_is_not_sent_to_another_origin_on_a_redirect(location: str) -> None:
    assert redirected_authorization(location) == [
        ("https://upstream.example/start", "Token k"),
        (location, None),
    ]


def test_authorization_follows_a_redirect_within_the_origin() -> None:
    seen = redirected_authorization("https://upstream.example/x")
    assert [auth for _, auth in seen] == ["Token k", "Token k"]


def test_origin_is_matched_case_insensitively() -> None:
    seen = redirected_authorization("https://upstream.example/x", origin="https://Upstream.Example")
    assert seen[0] == ("https://upstream.example/start", "Token k")


def test_the_headers_a_request_cannot_be_sent_without_are_always_kept() -> None:
    request = httpx2.Request("POST", "https://upstream.example/", content=b"{}")
    request.headers["X-Other"] = "1"
    asyncio.run(only_headers(frozenset(), {}, origin="https://upstream.example")(request))
    assert {"host", "content-length"} <= set(request.headers)
    assert "x-other" not in request.headers


def test_allow_list_names_are_case_insensitive() -> None:
    request = httpx2.Request("GET", "https://upstream.example/", headers={"Accept": "*/*"})
    asyncio.run(only_headers(frozenset({"Accept"}), {}, origin="https://upstream.example")(request))
    assert request.headers["accept"] == "*/*"


def generate(
    tmp_path: Path,
    fields: dict[str, tuple[str, ...]] | None = None,
    spec_path: Path | None = None,
    spec_url: str | None = None,
    client: httpx2.Client | None = None,
) -> str:
    output = tmp_path / "models.py"
    generate_response_models(
        operation_ids=["getThings"],
        fields={"Thing": ("name",)} if fields is None else fields,
        output=output,
        spec_path=spec_path,
        spec_url=spec_url,
        client=client,
    )
    return output.read_text()


def test_generated_model_is_trimmed_to_the_listed_fields(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(SPEC)
    models = generate(tmp_path, spec_path=spec)
    assert "class Thing(BaseModel)" in models
    assert 'name: str | None = Field(None, description="The name.")' in models
    assert "secret" not in models


def test_spec_is_fetched_from_a_url_with_the_given_client(tmp_path: Path) -> None:
    client = httpx2.Client(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(200, text=SPEC))
    )
    models = generate(tmp_path, spec_url="https://spec.example/openapi.yml", client=client)
    assert "class Thing(BaseModel)" in models


def test_exactly_one_spec_source_is_required(tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match="exactly one"):
        generate(tmp_path)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (
            'swagger: "2.0"\n',
            "spec.yml: only OpenAPI 3.0 specs are supported, got no openapi field",
        ),
        ("<html>not a spec</html>", "spec.yml: the spec is not a mapping but plain text: '<html>"),
        ("key: value: other\n", "not valid YAML or JSON"),
        ("openapi: 3.1.0\n", "got 3.1.0"),
        ("openapi: 3.0.3\npaths: {}\n", r"spec.yml: \d+ validation errors? for OpenAPI"),
    ],
)
def test_a_spec_the_generator_cannot_use_is_rejected(
    tmp_path: Path, content: str, message: str
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(content)
    with pytest.raises(ValueError, match=message):
        generate(tmp_path, spec_path=spec)


# Status codes and a discriminator mapping written as unquoted YAML integers.
INTEGER_KEYS_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /pets/{id}:
    get:
      operationId: getPet
      parameters:
        - {name: id, in: path, required: true, schema: {type: string}}
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Pet"}
        404:
          description: missing
components:
  schemas:
    Pet:
      type: object
      properties:
        kind: {type: integer}
        name: {type: string}
      discriminator:
        propertyName: kind
        mapping:
          1: "#/components/schemas/Pet"
"""


def test_a_spec_with_integer_keys_generates_models(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(INTEGER_KEYS_SPEC)
    output = tmp_path / "models.py"
    generate_response_models(spec_path=spec, operation_ids=["getPet"], output=output)
    assert "class Pet(BaseModel)" in output.read_text()


def test_a_spec_with_integer_keys_types_an_operation_with_its_200_response(
    tmp_path: Path,
) -> None:
    operations = operations_for(tmp_path, ["getPet"], INTEGER_KEYS_SPEC)
    assert 'GET_PET = Operation[Pet]("getPet", TypeAdapter(Pet))' in operations


def test_load_spec_keeps_every_key_as_written_and_leaves_values() -> None:
    spec = load_spec("""
responses:
  200: {description: ok}
  default: {description: error}
mapping: {01: a, 010: b, 0x1F: c, 1:30: d}
properties: {no: {type: string}, ~: {type: string}, 1.50: {type: number}}
example: {2024-01-01: 1.5}
enum: [200, true, null]
""")
    assert spec == {
        "responses": {"200": {"description": "ok"}, "default": {"description": "error"}},
        "mapping": {"01": "a", "010": "b", "0x1F": "c", "1:30": "d"},
        "properties": {
            "no": {"type": "string"},
            "~": {"type": "string"},
            "1.50": {"type": "number"},
        },
        "example": {"2024-01-01": 1.5},
        "enum": [200, True, None],
    }


def test_load_spec_lets_a_mapping_override_the_keys_it_merges() -> None:
    spec = load_spec("base: &base {x: 1, y: 2}\nmerged: {<<: *base, y: 3}\n")
    assert spec["merged"] == {"x": 1, "y": 3}


def test_load_spec_merges_an_anchor_that_itself_overrides_a_merge() -> None:
    spec = load_spec("""
base: &base {description: base, type: object}
paths:
  /things:
    inner: &inner {<<: *base, description: inner}
schemas:
  outer: {<<: *inner}
""")
    assert spec["schemas"] == {"outer": {"description": "inner", "type": "object"}}


def test_the_client_calls_a_spec_with_integer_keys() -> None:
    http = httpx2.AsyncClient(
        base_url="https://upstream.example",
        transport=httpx2.MockTransport(lambda _: httpx2.Response(200, json={"name": "Rex"})),
    )
    client = OperationClient(load_spec(INTEGER_KEYS_SPEC), http)
    pet = asyncio.run(client.call_untyped(Operation("getPet", OBJECT), id="p1"))
    assert pet == {"name": "Rex"}


@pytest.mark.parametrize(
    ("spec_text", "message"),
    [
        ("", "the spec is empty"),
        ("- openapi", "the spec is not a mapping but list"),
        ("responses:\n  200: a\n  '200': b\n", r"the key '200' repeats\n.*line 3, column 3"),
        ("? [a]\n: b\n", "a mapping key is not text"),
        (
            "a: &a {k: 1}\nb: &b {k: 2}\nc:\n  <<: *a\n  <<: *b\n",
            r"the merge key '<<' repeats\n.*line 5, column 3",
        ),
        ("key: value: other\n", "not valid YAML or JSON"),
    ],
)
def test_load_spec_rejects_text_that_is_not_a_spec(spec_text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        load_spec(spec_text)


def test_an_operation_missing_from_the_spec_is_named(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(SPEC)
    with pytest.raises(AssertionError, match=r"not in the spec: \['getMissing'\]"):
        generate_response_models(
            spec_path=spec,
            operation_ids=["getMissing"],
            fields={},
            output=tmp_path / "models.py",
        )


def test_input_bounds_are_not_carried_into_the_models(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(SPEC)
    models = generate(tmp_path, spec_path=spec, fields={})
    assert "qty: int | None" in models
    assert "ge=" not in models and "le=" not in models


def test_a_fields_key_that_names_no_generated_model_is_rejected(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(SPEC)
    with pytest.raises(AssertionError, match=r"not generated: \['Thnig'\]"):
        generate(tmp_path, spec_path=spec, fields={"Thnig": ("name",)})


def test_operations_without_a_named_response_schema_are_rejected(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(
        SPEC.replace(
            'schema: {type: array, items: {$ref: "#/components/schemas/Thing"}}',
            "schema: {type: array}",
        )
    )
    with pytest.raises(ValueError, match="has a response schema to generate"):
        generate(tmp_path, spec_path=spec)


def operations_for(
    tmp_path: Path,
    operation_ids: list[str],
    spec_text: str = SPEC,
    response_models: Mapping[str, str] | None = None,
) -> str:
    """The operations file of `operation_ids`, typed with the models `generate_response_models`
    writes for them unless `response_models` is given."""
    spec = tmp_path / "spec.yml"
    spec.write_text(spec_text)
    output = tmp_path / "operations.py"
    generate_operations(
        spec_path=spec,
        operation_ids=operation_ids,
        operation_module="mcp_openapi.upstream",
        models_module="models",
        response_models=(
            generate_response_models(
                spec_path=spec, operation_ids=operation_ids, output=tmp_path / "models.py"
            )
            if response_models is None
            else response_models
        ),
        output=output,
    )
    return output.read_text()


def test_each_operation_gets_a_constant_typed_with_its_response(tmp_path: Path) -> None:
    generated = operations_for(tmp_path, ["getThings", "getThing"])
    assert 'GET_THINGS = Operation[list[Thing]]("getThings", TypeAdapter(list[Thing]))' in generated
    assert 'GET_THING = Operation[Thing]("getThing", TypeAdapter(Thing))' in generated
    assert "from models import Thing\n" in generated


def test_generated_operations_keep_first_party_and_third_party_imports_apart(
    tmp_path: Path,
) -> None:
    (tmp_path / "models.py").write_text("")
    (tmp_path / "ruff.toml").write_text('src = ["."]\n')
    operations_for(tmp_path, ["getThings"])
    subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--select", "I", str(tmp_path / "operations.py")],
        check=True,
        cwd=tmp_path,
    )


def test_a_constant_for_an_operation_without_an_object_or_named_response_is_refused(
    tmp_path: Path,
) -> None:
    spec_text = SPEC.replace(" " * 16 + "type: object\n", " " * 16 + "type: string\n")
    assert POST_THING_FIELDS in spec_text
    with pytest.raises(ValueError, match="postThing: the success response is not an object"):
        operations_for(tmp_path, ["getThings", "postThing"], spec_text)


def test_a_response_written_in_place_gets_a_model_named_after_its_operation(
    tmp_path: Path,
) -> None:
    generated = operations_for(tmp_path, ["postThing"])
    assert (
        'POST_THING = Operation[PostThingResponse]("postThing", TypeAdapter(PostThingResponse))'
        in generated
    )
    assert "from models import PostThingResponse\n" in generated


def models_for(
    tmp_path: Path,
    spec_text: str,
    operation_ids: list[str],
    fields: dict[str, tuple[str, ...]] | None = None,
    allow_extra_fields: bool = False,
    snake_case_fields: bool = True,
) -> str:
    spec = tmp_path / "spec.yml"
    spec.write_text(spec_text)
    output = tmp_path / "models.py"
    generate_response_models(
        spec_path=spec,
        operation_ids=operation_ids,
        fields=fields,
        allow_extra_fields=allow_extra_fields,
        snake_case_fields=snake_case_fields,
        output=output,
    )
    return output.read_text()


def generated_model(path: Path, name: str) -> type[BaseModel]:
    module = ModuleType(f"generated_{path.parent.name}_{path.stem}")
    sys.modules[module.__name__] = module
    exec(compile(path.read_text(), str(path), "exec"), module.__dict__)  # noqa: S102
    return cast(type[BaseModel], getattr(module, name))


def validated(tmp_path: Path, name: str, payload: Mapping[str, object]) -> dict[str, object]:
    return generated_model(tmp_path / "models.py", name).model_validate(payload).model_dump()


def test_models_drop_undeclared_fields_unless_asked_to_keep_them(tmp_path: Path) -> None:
    body = {"name": "a", "unknown": "x"}
    models_for(tmp_path, SPEC, ["getThing"])
    assert "unknown" not in validated(tmp_path, "Thing", body)
    models_for(tmp_path, SPEC, ["getThing"], allow_extra_fields=True)
    assert validated(tmp_path, "Thing", body)["unknown"] == "x"


def test_a_field_cut_by_fields_stays_as_an_extra_when_extra_fields_are_kept(
    tmp_path: Path,
) -> None:
    models_for(tmp_path, SPEC, ["getThing"], fields={"Thing": ("name",)}, allow_extra_fields=True)
    assert "secret" not in generated_model(tmp_path / "models.py", "Thing").model_fields
    assert validated(tmp_path, "Thing", {"name": "a", "secret": "s"})["secret"] == "s"


NULLABLE_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /thing:
    get:
      operationId: getThing
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Thing"}
components:
  schemas:
    Thing:
      type: object
      required: [name, note]
      properties:
        name: {type: string}
        note: {type: string, nullable: true}
"""


def test_a_required_nullable_field_takes_null_and_a_required_field_does_not(
    tmp_path: Path,
) -> None:
    models_for(tmp_path, NULLABLE_SPEC, ["getThing"])
    thing = generated_model(tmp_path / "models.py", "Thing")

    assert thing.model_validate({"name": "a", "note": None}).model_dump() == {
        "name": "a",
        "note": None,
    }
    with pytest.raises(ValidationError):
        _ = thing.model_validate({"name": None, "note": "n"})
    with pytest.raises(ValidationError):
        _ = thing.model_validate({"name": "a"})


CASED_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /bar:
    get:
      operationId: getBar
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Bar"}
components:
  schemas:
    Bar:
      type: object
      properties:
        adjClose: {type: number}
        start-date: {type: string}
"""


def test_fields_are_snake_case_validate_from_the_spec_names_and_dump_back_to_them(
    tmp_path: Path,
) -> None:
    models_for(tmp_path, CASED_SPEC, ["getBar"])
    bar = generated_model(tmp_path / "models.py", "Bar").model_validate(
        {"adjClose": 1.5, "start-date": "2024-01-02"}
    )

    assert bar.model_dump() == {"adj_close": 1.5, "start_date": "2024-01-02"}
    assert bar.model_dump(by_alias=True) == {"adjClose": 1.5, "start-date": "2024-01-02"}


def test_fields_keep_the_spec_names_when_snake_case_is_turned_off(tmp_path: Path) -> None:
    models_for(tmp_path, CASED_SPEC, ["getBar"], snake_case_fields=False)

    assert set(generated_model(tmp_path / "models.py", "Bar").model_fields) == {
        "adjClose",
        "start_date",
    }


STRICT_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /strict:
    get:
      operationId: getStrict
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Strict"}
components:
  schemas:
    Strict:
      type: object
      additionalProperties: false
      properties: {a: {type: string}, secret: {type: string}}
"""


def test_a_model_trimmed_to_fields_accepts_the_fields_it_cut(tmp_path: Path) -> None:
    models_for(tmp_path, STRICT_SPEC, ["getStrict"], fields={"Strict": ("a",)})
    assert validated(tmp_path, "Strict", {"a": "1", "secret": "s"}) == {"a": "1"}


def test_a_model_written_for_a_response_in_place_has_the_fields_of_that_response(
    tmp_path: Path,
) -> None:
    generated = models_for(tmp_path, SPEC, ["postThing"])
    assert "class PostThingResponse(BaseModel):" in generated
    assert "ok: bool | None" in generated


def test_fields_trim_a_model_written_for_a_response_in_place(tmp_path: Path) -> None:
    generated = models_for(tmp_path, SPEC, ["postThing"], fields={"PostThingResponse": ("ok",)})
    assert "ok: bool | None" in generated
    assert "other" not in generated


def test_an_object_without_fields_is_not_made_into_an_empty_model(tmp_path: Path) -> None:
    spec_text = SPEC.replace(POST_THING_FIELDS, "")
    with pytest.raises(ValueError, match="postThing: the success response is not an object"):
        operations_for(tmp_path, ["getThings", "postThing"], spec_text)


ONE_OF_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /either:
    get:
      operationId: get-either
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema:
                oneOf:
                  - $ref: "#/components/schemas/A"
                  - $ref: "#/components/schemas/B"
components:
  schemas:
    A: {type: object, properties: {a: {type: string}}}
    B: {type: object, properties: {b: {type: string}}}
"""


def test_a_oneof_response_written_in_place_is_generated_with_its_alternatives(
    tmp_path: Path,
) -> None:
    generated = models_for(tmp_path, ONE_OF_SPEC, ["get-either"])
    assert "GetEitherResponse" in generated
    assert "A | B" in generated


def test_two_operations_cannot_make_the_same_model_name(tmp_path: Path) -> None:
    spec_text = ENVELOPE_SPEC.replace("components:", SECOND_COMPANIES_PATH + "components:")
    with pytest.raises(AssertionError, match="two operationIds make the model name"):
        models_for(tmp_path, spec_text, ["get-companies", "getCompanies"])


def test_two_operations_cannot_make_the_same_constant_name(tmp_path: Path) -> None:
    spec_text = SPEC.replace("operationId: getThing\n", "operationId: get-things\n")
    with pytest.raises(AssertionError, match="same constant name"):
        operations_for(tmp_path, ["getThings", "get-things"], spec_text)


def test_an_operation_id_that_does_not_make_a_valid_name_is_refused(tmp_path: Path) -> None:
    spec_text = SPEC.replace("operationId: postThing", "operationId: 2fa-status")
    with pytest.raises(AssertionError, match="invalid model name"):
        models_for(tmp_path, spec_text, ["2fa-status"])


SECOND_COMPANIES_PATH = """  /other:
    get:
      operationId: getCompanies
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object, properties: {x: {type: string}}}
"""

ENVELOPE_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /companies:
    get:
      operationId: get-companies
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema:
                allOf:
                  - $ref: "#/components/schemas/BaseResponse"
                  - type: object
                    properties:
                      data: {type: array, items: {$ref: "#/components/schemas/Company"}}
components:
  schemas:
    BaseResponse:
      type: object
      properties: {details: {type: string}}
    Company:
      type: object
      properties: {name: {type: string}}
"""


def test_an_allof_envelope_written_in_place_is_generated_with_the_schemas_it_uses(
    tmp_path: Path,
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(ENVELOPE_SPEC)
    models = tmp_path / "models.py"
    generate_response_models(spec_path=spec, operation_ids=["get-companies"], output=models)
    generated = models.read_text()
    assert "class GetCompaniesResponse(BaseResponse):" in generated
    assert "data: list[Company] | None" in generated
    assert (
        'GET_COMPANIES = Operation[GetCompaniesResponse]("get-companies", '
        "TypeAdapter(GetCompaniesResponse))"
    ) in operations_for(tmp_path, ["get-companies"], ENVELOPE_SPEC)


def test_a_model_name_made_from_an_operation_cannot_replace_a_schema_of_the_spec(
    tmp_path: Path,
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(
        ENVELOPE_SPEC.replace(
            "    Company:", "    GetCompaniesResponse:\n      type: object\n    Company:"
        )
    )
    with pytest.raises(AssertionError, match=r"already has \['GetCompaniesResponse'\]"):
        generate_response_models(
            spec_path=spec, operation_ids=["get-companies"], output=tmp_path / "models.py"
        )


def test_a_constant_for_an_operation_missing_from_the_spec_is_refused(tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match=r"not in the spec: \['getMissing'\]"):
        operations_for(tmp_path, ["getMissing"])


NESTED_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /parents:
    get:
      operationId: getParents
      responses:
        "200": {$ref: "#/components/responses/Parents"}
  /dangling:
    get:
      operationId: getDangling
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Missing"}
components:
  responses:
    Parents:
      description: ok
      content:
        application/json; charset=utf-8:
          schema: {type: array, items: {$ref: "#/components/schemas/Parent"}}
  schemas:
    Parent:
      type: object
      properties:
        kid: {$ref: "#/components/schemas/Kid"}
      additionalProperties: {$ref: "#/components/schemas/Extra"}
    Kid:
      type: object
      properties:
        leaf: {allOf: [{$ref: "#/components/schemas/Leaf"}]}
    Leaf: {type: object, properties: {name: {type: string}}}
    Extra: {type: object, properties: {note: {type: string}}}
    Unused: {type: object, properties: {name: {type: string}}}
"""


def models_from_nested_spec(tmp_path: Path, operation_id: str) -> Path:
    spec = tmp_path / "spec.yml"
    spec.write_text(NESTED_SPEC)
    output = tmp_path / "models.py"
    generate_response_models(spec_path=spec, operation_ids=[operation_id], fields={}, output=output)
    return output


def test_every_schema_a_response_reaches_is_generated_and_no_other(tmp_path: Path) -> None:
    models = models_from_nested_spec(tmp_path, "getParents").read_text()
    classes = {
        line.split("(")[0].removeprefix("class ")
        for line in models.splitlines()
        if line.startswith("class ")
    }
    assert classes == {"Parent", "Kid", "Leaf", "Extra"}


def test_a_response_that_refers_to_a_missing_schema_is_named(tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match="Missing is referenced but not in components.schemas"):
        models_from_nested_spec(tmp_path, "getDangling")


def test_a_response_defined_in_components_is_resolved(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(NESTED_SPEC)
    output = tmp_path / "operations.py"
    generate_operations(
        spec_path=spec,
        operation_ids=["getParents"],
        operation_module="mcp_openapi.upstream",
        models_module="models",
        response_models=generate_response_models(
            spec_path=spec, operation_ids=["getParents"], output=tmp_path / "models.py"
        ),
        output=output,
    )
    assert (
        'GET_PARENTS = Operation[list[Parent]]("getParents", TypeAdapter(list[Parent]))'
        in output.read_text()
    )


@pytest.mark.parametrize(
    ("operation_id", "remove_prefix", "expected"),
    [
        ("getDailyPrices", "", "get_daily_prices"),
        ("getDailyPrices", "get_", "daily_prices"),
        ("testConnection", "get_", "test_connection"),
        ("get-companies-kyckrId", "", "get_companies_kyckr_id"),
        ("post-orders", "post_", "orders"),
        ("get2FaStatus", "", "get2_fa_status"),
    ],
)
def test_mcp_name_is_snake_case_for_camel_and_kebab_case_ids(
    operation_id: str, remove_prefix: str, expected: str
) -> None:
    assert mcp_name(operation_id, remove_prefix=remove_prefix) == expected


def served_tools(exposed: dict[str, MCPType], spec: str = SPEC) -> dict[str, Tool]:
    mcp = FastMCP.from_openapi(
        openapi_spec=load_spec(spec),
        client=httpx2.AsyncClient(base_url="https://upstream.example"),
        route_map_fn=route_map(exposed),
        mcp_component_fn=set_tool_hints,
    )
    return {tool.name: tool for tool in asyncio.run(mcp.list_tools())}


def test_route_map_serves_the_listed_operations_and_hides_the_rest() -> None:
    assert set(served_tools({"getThings": MCPType.TOOL, "postThing": MCPType.TOOL})) == {
        "getThings",
        "postThing",
    }


def test_generated_tools_are_open_world_and_read_only_only_for_get() -> None:
    tools = served_tools({"getThings": MCPType.TOOL, "postThing": MCPType.TOOL})
    hints = {
        name: (tool.annotations.read_only_hint, tool.annotations.open_world_hint)
        for name, tool in tools.items()
        if tool.annotations
    }
    assert hints == {"getThings": (True, True), "postThing": (False, True)}


def test_fastmcp_serves_a_spec_with_integer_keys_with_its_200_response() -> None:
    tool = served_tools({"getPet": MCPType.TOOL}, INTEGER_KEYS_SPEC)["getPet"]
    assert tool.output_schema is not None
    assert tool.output_schema["properties"] == {
        "kind": {"type": "integer"},
        "name": {"type": "string"},
    }


SHAPES_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /typed:
    get:
      operationId: get-typed
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema:
                type: object
                allOf:
                  - $ref: "#/components/schemas/Base"
                  - properties: {rows: {type: array, items: {$ref: "#/components/schemas/Row"}}}
  /untyped:
    get:
      operationId: get-untyped
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema:
                properties: {total: {type: integer}}
  /empty:
    delete:
      operationId: delete-empty
      responses:
        "204": {description: gone}
components:
  schemas:
    Base:
      type: object
      properties: {kind: {type: string, enum: [a], pattern: "^a$"}}
    Row:
      type: object
      properties: {size: {type: integer, minimum: 1}, tag: {type: string, enum: [x]}}
"""

_OK = """        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Thing"}"""
_ACCEPTED_THEN_OK = (
    """        "202":
          description: accepted
          content:
            application/json:
              schema: {type: array, items: {$ref: "#/components/schemas/Thing"}}
"""
    + _OK
)
TWO_CODES_SPEC = SPEC.replace(_OK, _ACCEPTED_THEN_OK)


def test_an_object_with_allof_or_with_fields_but_no_type_is_a_model_written_in_place(
    tmp_path: Path,
) -> None:
    models_for(tmp_path, SHAPES_SPEC, ["get-typed", "get-untyped"])
    assert validated(tmp_path, "GetUntypedResponse", {"total": 3}) == {"total": 3}
    assert validated(tmp_path, "GetTypedResponse", {"kind": "a"})["kind"] == "a"


def test_input_constraints_are_not_carried_into_the_models_inside_allof_and_arrays(
    tmp_path: Path,
) -> None:
    models_for(tmp_path, SHAPES_SPEC, ["get-typed"])
    reply = validated(
        tmp_path, "GetTypedResponse", {"kind": "other", "rows": [{"size": 0, "tag": "other"}]}
    )
    assert reply["kind"] == "other"
    assert reply["rows"] == [{"size": 0, "tag": "other"}]


SUBTYPES_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /shapes/{id}:
    get:
      operationId: get-shape
      parameters:
        - {name: id, in: path, required: true, schema: {type: string}}
      responses:
        200:
          description: ok
          content:
            application/json:
              schema:
                oneOf:
                  - $ref: "#/components/schemas/Circle"
                  - $ref: "#/components/schemas/Square"
                discriminator:
                  propertyName: kind
                  mapping:
                    CIRCLE: "#/components/schemas/Circle"
                    SQUARE: "#/components/schemas/Square"
components:
  schemas:
    Circle:
      required: [kind, radius]
      allOf:
        - type: object
          properties: {radius: {type: number}}
        - $ref: "#/components/schemas/Kind"
    Square:
      required: [kind, side]
      allOf:
        - allOf:
            - $ref: "#/components/schemas/Kind"
            - type: object
              properties: {side: {type: number}, size: {type: number}}
    Kind:
      type: object
      properties: {kind: {type: string, enum: [CIRCLE, SQUARE]}, size: {type: string}}
"""


def test_a_subtype_keeps_a_field_of_its_base_as_the_base_declares_it(tmp_path: Path) -> None:
    models_for(tmp_path, SUBTYPES_SPEC, ["get-shape"])
    for name, body in (("Circle", {"radius": 2.0}), ("Square", {"side": 1.0})):
        model = generated_model(tmp_path / "models.py", name)
        assert not model.model_fields["kind"].is_required()
        assert model.model_validate(body).model_dump()["kind"] is None
    square = generated_model(tmp_path / "models.py", "Square")
    assert (
        square.model_validate({"side": 1.0, "kind": "TRIANGLE"}).model_dump()["kind"] == "TRIANGLE"
    )
    for name, own in (("Circle", "radius"), ("Square", "side")):
        assert generated_model(tmp_path / "models.py", name).model_fields[own].is_required()


def test_a_subtype_that_declares_a_field_of_its_base_again_parses_it_with_its_own_type(
    tmp_path: Path,
) -> None:
    models_for(tmp_path, SUBTYPES_SPEC, ["get-shape"])
    square = generated_model(tmp_path / "models.py", "Square")
    assert square.model_validate({"side": 1.0, "size": 2.5}).model_dump()["size"] == 2.5


NAMED_ROOTS_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /tags:
    get:
      operationId: listTags
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Tags"}
  /pet:
    get:
      operationId: getPet
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Pet"}
  /pets:
    get:
      operationId: listPets
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {type: array, items: {$ref: "#/components/schemas/Pet"}}
  /tags/count:
    get:
      operationId: countTags
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/TagCount"}
  /badges:
    get:
      operationId: listBadges
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Badges"}
  /labels:
    get:
      operationId: getLabels
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Labels"}
  /shelter:
    get:
      operationId: getShelter
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Shelter"}
  /scores:
    get:
      operationId: listScores
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Scores"}
  /holder:
    get:
      operationId: getHolder
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Holder"}
components:
  schemas:
    Tag:
      type: object
      properties: {label: {type: string}}
    Tags: {type: array, items: {$ref: "#/components/schemas/Tag"}}
    Cat:
      type: object
      properties: {purrs: {type: boolean}}
    Dog:
      type: object
      properties: {barks: {type: boolean}}
    Pet:
      oneOf: [{$ref: "#/components/schemas/Cat"}, {$ref: "#/components/schemas/Dog"}]
    TagCount: {type: integer}
    Scores: {type: array, items: {type: integer}}
    Labels: {type: object, additionalProperties: {type: string}}
    Shelter:
      type: object
      properties: {name: {type: string}}
      oneOf: [{$ref: "#/components/schemas/Cat"}, {$ref: "#/components/schemas/Dog"}]
    Badges:
      type: array
      items: {type: object, properties: {name: {type: string}}}
    Holder:
      type: object
      properties:
        tags: {$ref: "#/components/schemas/Tags"}
        pet: {$ref: "#/components/schemas/Pet"}
        count: {$ref: "#/components/schemas/TagCount"}
        badges: {$ref: "#/components/schemas/Badges"}
        labels: {$ref: "#/components/schemas/Labels"}
        shelter: {$ref: "#/components/schemas/Shelter"}
"""


def test_a_response_that_names_a_schema_other_schemas_use_without_a_class_gets_a_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(NAMED_ROOTS_SPEC)
    ids = [
        "listTags",
        "getPet",
        "listPets",
        "countTags",
        "listBadges",
        "getLabels",
        "getShelter",
        "getHolder",
    ]
    generate_operations(
        spec_path=spec,
        operation_ids=ids,
        operation_module="mcp_openapi.upstream",
        models_module="pet_models",
        response_models=generate_response_models(
            spec_path=spec, operation_ids=ids, output=tmp_path / "pet_models.py"
        ),
        output=tmp_path / "pet_operations.py",
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    operations = import_module("pet_operations")

    assert parsed(operations, "LIST_TAGS", [{"label": "a"}]) == [{"label": "a"}]
    assert parsed(operations, "GET_PET", {"barks": True}) == {"barks": True}
    assert parsed(operations, "LIST_PETS", [{"purrs": True}]) == [{"purrs": True}]
    assert parsed(operations, "COUNT_TAGS", 3) == 3
    assert parsed(operations, "LIST_BADGES", [{"name": "a"}]) == [{"name": "a"}]
    assert parsed(operations, "GET_LABELS", {"a": "b"}) == {"a": "b"}
    assert parsed(operations, "GET_SHELTER", {"name": "n", "barks": True}) == {
        "name": "n",
        "barks": True,
    }


def test_a_response_that_names_a_schema_no_other_model_uses_imports_it_by_its_own_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(NAMED_ROOTS_SPEC)
    ids = ["getPet", "listPets", "countTags", "getLabels", "listTags", "listScores", "listBadges"]
    output = tmp_path / "own_operations.py"
    generate_operations(
        spec_path=spec,
        operation_ids=ids,
        operation_module="mcp_openapi.upstream",
        models_module="own_models",
        response_models=generate_response_models(
            spec_path=spec, operation_ids=ids, output=tmp_path / "own_models.py"
        ),
        output=output,
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    operations = import_module("own_operations")

    written = output.read_text()
    assert "from own_models import Badges, Labels, Pet, Scores, Tag, TagCount\n" in written
    assert 'LIST_BADGES = Operation[Badges]("listBadges", TypeAdapter(Badges))' in written
    assert 'LIST_TAGS = Operation[list[Tag]]("listTags", TypeAdapter(list[Tag]))' in written
    assert 'LIST_SCORES = Operation[Scores]("listScores", TypeAdapter(Scores))' in written
    assert "Response" not in (tmp_path / "own_models.py").read_text()
    assert parsed(operations, "LIST_TAGS", [{"label": "a"}]) == [{"label": "a"}]
    assert parsed(operations, "LIST_SCORES", [1, 2]) == [1, 2]
    assert parsed(operations, "LIST_BADGES", [{"name": "a"}]) == [{"name": "a"}]
    assert parsed(operations, "GET_PET", {"barks": True}) == {"barks": True}
    assert parsed(operations, "LIST_PETS", [{"purrs": True}]) == [{"purrs": True}]
    assert parsed(operations, "COUNT_TAGS", 3) == 3
    assert parsed(operations, "GET_LABELS", {"a": "b"}) == {"a": "b"}


ROOT_SHAPES_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /tree:
    get:
      operationId: getTree
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Tree"}
  /wrapper:
    get:
      operationId: getWrapper
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Wrapper"}
  /bag:
    get:
      operationId: getBag
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Bag"}
  /holder:
    get:
      operationId: getHolder
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Holder"}
  /sub:
    get:
      operationId: getSub
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Sub"}
  /alias:
    get:
      operationId: getAlias
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Alias"}
components:
  schemas:
    Leaf: {type: object, properties: {name: {type: string}}}
    Other: {type: object, properties: {n: {type: string}}}
    Tree:
      oneOf:
        - $ref: "#/components/schemas/Leaf"
        - {type: array, items: {$ref: "#/components/schemas/Tree"}}
    Bag: {type: object, additionalProperties: {type: string}}
    Wrapper:
      type: object
      properties: {a: {type: string}, bag: {$ref: "#/components/schemas/Bag"}}
      oneOf: [{$ref: "#/components/schemas/Leaf"}, {$ref: "#/components/schemas/Other"}]
    Pet:
      oneOf: [{$ref: "#/components/schemas/Leaf"}, {$ref: "#/components/schemas/Other"}]
    Sub:
      allOf: [{$ref: "#/components/schemas/Pet"}, {type: object, properties: {x: {type: string}}}]
    Alias:
      allOf: [{$ref: "#/components/schemas/Bag"}]
    Holder:
      type: object
      properties:
        wrapper: {$ref: "#/components/schemas/Wrapper"}
        sub: {$ref: "#/components/schemas/Sub"}
        alias: {$ref: "#/components/schemas/Alias"}
"""


def test_a_schema_that_only_refers_to_itself_is_imported_by_its_own_name(tmp_path: Path) -> None:
    generated = operations_for(tmp_path, ["getTree"], ROOT_SHAPES_SPEC)
    assert 'GET_TREE = Operation[Tree]("getTree", TypeAdapter(Tree))' in generated
    assert "GetTreeResponse" not in (tmp_path / "models.py").read_text()


def test_a_schema_only_a_trimmed_copy_refers_to_still_gets_a_model(tmp_path: Path) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(
        ROOT_SHAPES_SPEC.replace('        sub: {$ref: "#/components/schemas/Sub"}\n', "")
    )
    generated = generate_response_models(
        spec_path=spec,
        operation_ids=["getHolder", "getWrapper", "getBag"],
        fields={"Wrapper": ("a",)},
        output=tmp_path / "models.py",
    )
    assert generated == {
        "getHolder": "Holder",
        "getWrapper": "GetWrapperResponse",
        "getBag": "GetBagResponse",
    }
    bag = generated_model(tmp_path / "models.py", "GetBagResponse")
    assert bag.model_validate({"k": "v"}).model_dump() == {"k": "v"}


def test_an_allof_that_another_model_puts_in_place_gets_a_response_model(
    tmp_path: Path,
) -> None:
    generated = models_for_operations(
        tmp_path, ROOT_SHAPES_SPEC, ["getSub", "getAlias", "getHolder"]
    )

    assert generated == {
        "getSub": "GetSubResponse",
        "getAlias": "GetAliasResponse",
        "getHolder": "Holder",
    }
    sub = generated_model(tmp_path / "models.py", "GetSubResponse")
    assert sub.model_validate({"name": "n", "x": "y"}).model_dump() == {"name": "n", "x": "y"}
    alias = generated_model(tmp_path / "models.py", "GetAliasResponse")
    assert alias.model_validate({"k": "v"}).model_dump() == {"k": "v"}


DUPLICATE_SCHEMAS_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /a:
    get:
      operationId: getA
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/my-schema"}
  /b:
    get:
      operationId: getB
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/My_Schema"}
components:
  schemas:
    my-schema: {type: object, properties: {a: {type: string}}}
    My_Schema: {type: object, properties: {a: {type: string}}}
"""


def test_a_response_datamodel_codegen_writes_no_model_of_is_named(tmp_path: Path) -> None:
    with pytest.raises(
        ValueError, match=r"wrote no model of these responses: \['getA: my-schema'\]"
    ):
        models_for(tmp_path, DUPLICATE_SCHEMAS_SPEC, ["getA", "getB"])


def models_for_operations(
    tmp_path: Path, spec_text: str, operation_ids: list[str]
) -> dict[str, str]:
    spec = tmp_path / "spec.yml"
    spec.write_text(spec_text)
    return generate_response_models(
        spec_path=spec, operation_ids=operation_ids, output=tmp_path / "models.py"
    )


CYCLIC_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /loop:
    get:
      operationId: getLoop
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Loop"}
components:
  schemas:
    Loop:
      allOf:
        - $ref: "#/components/schemas/Knot"
        - {type: object, properties: {a: {type: integer}}}
    Knot:
      allOf:
        - $ref: "#/components/schemas/Loop"
        - {type: object, properties: {a: {type: string}}}
"""


def test_a_schema_that_inherits_from_itself_is_named(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="inherits from itself through allOf"):
        models_for(tmp_path, CYCLIC_SPEC, ["getLoop"])


def test_an_operation_left_out_of_the_response_models_is_named(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="getBag has no response model: it was left out"):
        operations_for(tmp_path, ["getBag"], ROOT_SHAPES_SPEC, response_models={})


def parsed(operations: ModuleType, constant: str, body: object) -> object:
    """`body` parsed by the operation `constant` and dumped back to plain data."""
    adapter = cast(Operation[object], getattr(operations, constant)).adapter
    return cast(object, adapter.dump_python(adapter.validate_python(body)))


CHAINED_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /leaf:
    get:
      operationId: getLeaf
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Leaf"}
components:
  schemas:
    Root:
      type: object
      properties: {x: {type: string}}
    Branch:
      allOf:
        - $ref: "#/components/schemas/Root"
        - type: object
          properties: {x: {type: integer}, y: {type: string}}
    Leaf:
      allOf:
        - $ref: "#/components/schemas/Branch"
        - type: object
          properties: {y: {type: number}}
"""


def test_a_field_a_base_declares_again_keeps_that_type_when_a_subtype_copies_the_base(
    tmp_path: Path,
) -> None:
    models_for(tmp_path, CHAINED_SPEC, ["getLeaf"])
    leaf = generated_model(tmp_path / "models.py", "Leaf")
    assert leaf.model_validate({"x": 3, "y": 1.5}).model_dump() == {"x": 3, "y": 1.5}


SIBLING_REQUIRED_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /thing:
    get:
      operationId: getThing
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Thing"}
components:
  schemas:
    Thing:
      allOf:
        - type: object
          properties: {id: {type: string}, name: {type: string}}
        - type: object
          required: [id]
"""


def test_a_field_one_allof_part_declares_and_another_requires_stays_required(
    tmp_path: Path,
) -> None:
    models_for(tmp_path, SIBLING_REQUIRED_SPEC, ["getThing"])
    thing = generated_model(tmp_path / "models.py", "Thing")

    with pytest.raises(ValidationError, match="id"):
        thing.model_validate({"name": "a"})


REDECLARED_REQUIRED_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /leaf:
    get:
      operationId: getLeaf
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Leaf"}
    post:
      operationId: postLeaf
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Leaf"}
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Leaf"}
components:
  schemas:
    Base:
      type: object
      required: [key]
      properties: {key: {type: string}, size: {type: string}}
    Leaf:
      allOf:
        - $ref: "#/components/schemas/Base"
        - type: object
          properties: {key: {type: string}, size: {type: integer}}
"""


def test_a_field_a_base_requires_stays_required_when_a_flattened_subtype_declares_it_again(
    tmp_path: Path,
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(REDECLARED_REQUIRED_SPEC)
    generate_response_models(spec_path=spec, operation_ids=["getLeaf"], output=tmp_path / "m.py")
    generate_request_models(spec_path=spec, operation_ids=["postLeaf"], output=tmp_path / "r.py")

    with pytest.raises(ValidationError, match="key"):
        generated_model(tmp_path / "m.py", "Leaf").model_validate({"size": 1})
    with pytest.raises(ValidationError, match="key"):
        generated_model(tmp_path / "r.py", "LeafInput").model_validate({"size": 1})


def test_a_field_a_base_requires_and_marks_read_only_is_not_required_in_a_request(
    tmp_path: Path,
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(
        REDECLARED_REQUIRED_SPEC.replace(
            "properties: {key: {type: string}, size: {type: string}}",
            "properties: {key: {type: string, readOnly: true}, size: {type: string}}",
        )
    )
    generate_request_models(spec_path=spec, operation_ids=["postLeaf"], output=tmp_path / "r.py")

    leaf = generated_model(tmp_path / "r.py", "LeafInput").model_validate({"size": 1})

    assert leaf.model_dump(exclude_none=True) == {"size": 1}


READ_ONLY_PART_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /things:
    post:
      operationId: postThing
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [id, name]
              properties: {name: {type: string}}
              allOf:
                - type: object
                  properties: {id: {type: string, readOnly: true}}
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {type: object, properties: {id: {type: string}}}
"""


@pytest.mark.parametrize("read_only_first", [True, False])
def test_a_field_one_anyof_alternative_marks_read_only_is_not_required_whatever_the_order(
    tmp_path: Path, read_only_first: bool
) -> None:
    writable = "- type: object\n                  properties: {id: {type: string}}\n"
    read_only = (
        "- type: object\n                  properties: {id: {type: string, readOnly: true}}\n"
    )
    first, second = (read_only, writable) if read_only_first else (writable, read_only)
    spec = tmp_path / "spec.yml"
    spec.write_text(
        READ_ONLY_PART_SPEC.replace("allOf:", "anyOf:").replace(
            "- type: object\n                  properties: {id: {type: string, readOnly: true}}\n",
            f"{first}                {second}",
        )
    )
    generate_request_models(spec_path=spec, operation_ids=["postThing"], output=tmp_path / "r.py")

    for alternative in ["PostThingBody1", "PostThingBody2"]:
        body = generated_model(tmp_path / "r.py", alternative)
        assert body.model_validate({"name": "a"}).model_dump(exclude_none=True) == {"name": "a"}


def test_a_required_field_an_inline_part_marks_read_only_is_left_out_of_a_request(
    tmp_path: Path,
) -> None:
    spec = tmp_path / "spec.yml"
    spec.write_text(READ_ONLY_PART_SPEC)
    generate_request_models(spec_path=spec, operation_ids=["postThing"], output=tmp_path / "r.py")

    body = generated_model(tmp_path / "r.py", "PostThingBody")

    assert body.model_validate({"name": "a"}).model_dump(exclude_none=True) == {"name": "a"}
    with pytest.raises(ValidationError, match="name"):
        body.model_validate({})


COPIED_SHELTER_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /shelter:
    get:
      operationId: getShelter
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Shelter"}
  /holder:
    get:
      operationId: getHolder
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Holder"}
components:
  schemas:
    Cat:
      type: object
      properties: {purrs: {type: boolean}}
    Shelter:
      type: object
      properties: {name: {type: string}, note: {type: string}}
      oneOf: [{$ref: "#/components/schemas/Cat"}]
    Holder:
      type: object
      properties: {shelter: {$ref: "#/components/schemas/Shelter"}}
"""


@pytest.mark.parametrize(
    ("fields", "keeps_note"),
    [
        ({"Shelter": ("name",)}, False),
        ({"Shelter": ("name",), "GetShelterResponse": ("name", "note")}, True),
    ],
)
def test_a_response_that_copies_a_component_is_trimmed_as_the_component_unless_fields_names_it(
    tmp_path: Path, fields: dict[str, tuple[str, ...]], keeps_note: bool
) -> None:
    models = models_for(tmp_path, COPIED_SHELTER_SPEC, ["getShelter", "getHolder"], fields)

    assert "GetShelterResponse" in models
    assert ("note" in models) is keeps_note


def test_a_response_that_copies_a_component_through_an_alias_is_trimmed_as_the_component(
    tmp_path: Path,
) -> None:
    aliased = COPIED_SHELTER_SPEC.replace(
        '$ref: "#/components/schemas/Shelter"', '$ref: "#/components/schemas/Alias"'
    ).replace("    Holder:\n", '    Alias: {$ref: "#/components/schemas/Shelter"}\n    Holder:\n')

    models = models_for(tmp_path, aliased, ["getShelter", "getHolder"], {"Shelter": ("name",)})

    assert "GetShelterResponse" in models
    assert "note" not in models


def test_a_deep_chain_of_inline_allof_parts_is_generated(tmp_path: Path) -> None:
    deep: dict[str, object] = {"type": "object", "properties": {"x": {"type": "string"}}}
    for _ in range(30):
        deep = {"allOf": [deep]}
    spec = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/deep": {
                "get": {
                    "operationId": "getDeep",
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"application/json": {"schema": deep}},
                        }
                    },
                }
            }
        },
    }

    models_for(tmp_path, json.dumps(spec), ["getDeep"])

    assert generated_model(tmp_path / "models.py", "GetDeepResponse").model_validate({"x": "a"})


def test_a_response_model_whose_name_a_component_took_is_imported_under_the_name_it_got(
    tmp_path: Path,
) -> None:
    company = """      properties:
        name: {type: string}
        last: {$ref: "#/components/schemas/getCompaniesResponse"}
    getCompaniesResponse: {type: object, properties: {x: {type: string}}}"""
    spec_text = ENVELOPE_SPEC.replace("      properties: {name: {type: string}}", company)

    generated = operations_for(tmp_path, ["get-companies"], spec_text)

    assert "from models import GetCompaniesResponse1\n" in generated
    envelope = {"details": "d", "data": [{"name": "a", "last": {"x": "b"}}]}
    assert validated(tmp_path, "GetCompaniesResponse1", envelope) == envelope


TAKEN_NAME_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /venue:
    get:
      operationId: getVenue
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/venue"}
  /event:
    get:
      operationId: getEvent
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Event"}
components:
  schemas:
    Event:
      type: object
      properties:
        venue: {type: object, properties: {seats: {type: integer}}}
    venue:
      type: object
      properties: {city: {type: string}}
"""


def test_a_returned_schema_whose_model_name_another_model_took_is_imported_under_the_name_it_got(
    tmp_path: Path,
) -> None:
    generated = operations_for(tmp_path, ["getEvent", "getVenue"], TAKEN_NAME_SPEC)

    assert 'GET_VENUE = Operation[Venue1]("getVenue", TypeAdapter(Venue1))' in generated
    assert validated(tmp_path, "Venue1", {"city": "c"}) == {"city": "c"}


def test_a_response_without_a_json_body_is_named(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="delete-empty: the success response has no JSON body"):
        operations_for(tmp_path, ["delete-empty"], SHAPES_SPEC, response_models={})


def test_an_operation_id_without_letters_or_digits_is_refused(tmp_path: Path) -> None:
    spec_text = SPEC.replace("operationId: getThings", 'operationId: "--"')
    with pytest.raises(AssertionError, match="invalid constant name"):
        operations_for(tmp_path, ["--"], spec_text)
    spec_text = SPEC.replace("operationId: postThing", 'operationId: "--"')
    with pytest.raises(AssertionError, match="no letters or digits"):
        models_for(tmp_path, spec_text, ["--"])


def test_an_operation_id_with_characters_a_name_would_lose_is_refused(tmp_path: Path) -> None:
    spec_text = SPEC.replace("operationId: getThings", "operationId: getÜbersicht")
    with pytest.raises(AssertionError, match="characters"):
        operations_for(tmp_path, ["getÜbersicht"], spec_text)


def test_the_lowest_success_code_gives_the_model_of_an_operation(tmp_path: Path) -> None:
    generated = operations_for(tmp_path, ["getThing"], TWO_CODES_SPEC)
    assert 'GET_THING = Operation[Thing]("getThing", TypeAdapter(Thing))' in generated


def test_arguments_that_are_none_are_not_sent() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"name": "a"})

    asyncio.run(api(handler).call_untyped(Operation("getThing", OBJECT), name="a", since=None))

    assert seen[0].url.query == b""


def test_a_timeout_is_an_upstream_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("timed out", request=request)

    with pytest.raises(UpstreamError, match="timed out"):
        asyncio.run(api(handler).call_untyped(Operation("getThings", ROWS)))


def test_a_request_without_a_free_connection_says_so() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.PoolTimeout("", request=request)

    with pytest.raises(
        UpstreamError,
        match=r"^No free connection to the upstream for GET https://upstream\.example/",
    ):
        asyncio.run(api(handler).call_untyped(Operation("getThings", ROWS)))


def test_the_error_body_in_the_message_is_cut_at_200_characters() -> None:
    with pytest.raises(UpstreamError) as raised:
        get_things({"detail": "x" * 500}, status=502)
    assert len(str(raised.value)) < 300


INLINE_ONLY_SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /in:
    get:
      operationId: getIn
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object, properties: {a: {type: string}}}
  /map:
    get:
      operationId: getMap
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: object, additionalProperties: {type: string}}
"""


def test_a_spec_without_components_generates_the_models_written_in_place(tmp_path: Path) -> None:
    models_for(tmp_path, INLINE_ONLY_SPEC, ["getIn"])
    assert validated(tmp_path, "GetInResponse", {"a": "x"}) == {"a": "x"}


def test_a_response_that_is_a_map_is_a_model_written_in_place(tmp_path: Path) -> None:
    models_for(tmp_path, INLINE_ONLY_SPEC, ["getMap"])
    assert validated(tmp_path, "GetMapResponse", {"any": "x"}) == {"any": "x"}


def test_an_operation_id_with_a_quote_still_writes_a_module_that_imports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec_text = SPEC.replace("operationId: getThings", 'operationId: "get\\"x"')
    models_for(tmp_path, spec_text, ["getThing"])
    generated = operations_for(tmp_path, ['get"x'], spec_text)
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    monkeypatch.delitem(sys.modules, "models", raising=False)
    namespace: dict[str, object] = {}
    exec(compile(generated, "operations.py", "exec"), namespace)  # noqa: S102
    operation = cast(Operation[object], namespace["GET_X"])
    assert operation.operation_id == 'get"x'


def test_an_operation_id_with_characters_a_model_name_would_lose_is_refused(
    tmp_path: Path,
) -> None:
    spec_text = SPEC.replace("operationId: postThing", "operationId: postÜbersicht")
    with pytest.raises(AssertionError, match="characters a name would lose"):
        models_for(tmp_path, spec_text, ["postÜbersicht"])


CODEGEN_CONFIG = """
[tool.mcp-openapi]
spec = "spec.yml"
operation-ids = ["getThings"]
operation-module = "mcp_openapi.upstream"
models-module = "models"
models-output = "out/models.py"
operations-output = "out/operations.py"
"""


def test_cli_generates_models_and_operations_from_the_pyproject_table(tmp_path: Path) -> None:
    (tmp_path / "spec.yml").write_text(SPEC)
    (tmp_path / "pyproject.toml").write_text(
        CODEGEN_CONFIG + '[tool.mcp-openapi.fields]\nThing = ["name"]\n'
    )
    (tmp_path / "out").mkdir()

    main([str(tmp_path)])

    assert "class Thing(BaseModel)" in (tmp_path / "out/models.py").read_text()
    assert "GET_THINGS" in (tmp_path / "out/operations.py").read_text()


def test_cli_generates_models_for_more_operations_than_it_makes_constants_for(
    tmp_path: Path,
) -> None:
    (tmp_path / "spec.yml").write_text(SPEC)
    config = CODEGEN_CONFIG.replace(
        'operation-ids = ["getThings"]',
        'operation-ids = ["getThings"]\nresponse-operation-ids = ["getThings", "postThing"]',
    )
    (tmp_path / "pyproject.toml").write_text(config)
    (tmp_path / "out").mkdir()

    main([str(tmp_path)])

    assert "POST_THING" not in (tmp_path / "out/operations.py").read_text()
    assert "PostThingResponse" in (tmp_path / "out/models.py").read_text()


def test_cli_generates_the_response_models_of_operations_response_operation_ids_leaves_out(
    tmp_path: Path,
) -> None:
    (tmp_path / "spec.yml").write_text(SPEC)
    config = CODEGEN_CONFIG.replace(
        'operation-ids = ["getThings"]',
        'operation-ids = ["getThing"]\nresponse-operation-ids = ["getThings"]',
    )
    (tmp_path / "pyproject.toml").write_text(config)
    (tmp_path / "out").mkdir()

    main([str(tmp_path)])

    assert "GET_THING = Operation[Thing]" in (tmp_path / "out/operations.py").read_text()


def test_cli_rejects_an_unknown_key_in_the_table(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(CODEGEN_CONFIG + "operation-id = []\n")

    with pytest.raises(ValidationError, match="operation-id"):
        main([str(tmp_path)])


def test_cli_imports_an_operation_id_list_given_as_module_and_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "codegen_routes_fixture.py").write_text(
        'IDS = ["getThings"]\nFIELDS = {"Thing": ("name",)}\n'
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    (tmp_path / "spec.yml").write_text(SPEC)
    (tmp_path / "pyproject.toml").write_text(
        CODEGEN_CONFIG.replace('["getThings"]', '"codegen_routes_fixture:IDS"')
        + 'fields = "codegen_routes_fixture:FIELDS"\n'
    )
    (tmp_path / "out").mkdir()

    main([str(tmp_path)])

    assert "GET_THINGS" in (tmp_path / "out/operations.py").read_text()
    assert "secret" not in (tmp_path / "out/models.py").read_text()


def test_cli_rejects_an_operation_id_reference_without_a_name(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(CODEGEN_CONFIG.replace('["getThings"]', '"routes"'))

    with pytest.raises(ValidationError, match="module:NAME"):
        main([str(tmp_path)])


def codegen_project(tmp_path: Path, config: str = CODEGEN_CONFIG) -> Path:
    (tmp_path / "spec.yml").write_text(SPEC)
    (tmp_path / "pyproject.toml").write_text(config)
    (tmp_path / "out").mkdir()
    return tmp_path


def test_cli_check_passes_when_the_generated_files_are_current(tmp_path: Path) -> None:
    main([str(codegen_project(tmp_path))])

    main([str(tmp_path), "--check"])


def test_cli_check_fails_on_a_stale_file_and_leaves_it_as_it_was(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main([str(codegen_project(tmp_path))])
    operations = tmp_path / "out/operations.py"
    edited = operations.read_text().replace("GET_THINGS", "GET_ROWS")
    operations.write_text(edited)

    with pytest.raises(SystemExit) as exit_info:
        main([str(tmp_path), "--check"])

    assert exit_info.value.code == 1
    assert f"{operations} is stale:" in capsys.readouterr().out
    assert operations.read_text() == edited


def test_cli_check_fails_on_a_file_never_generated_and_does_not_leave_it(tmp_path: Path) -> None:
    codegen_project(tmp_path)

    with pytest.raises(SystemExit) as exit_:
        main([str(tmp_path), "--check"])

    assert exit_.value.code == 1
    assert not (tmp_path / "out/models.py").exists()


def test_cli_refresh_spec_vendors_a_json_source_as_yaml_and_regenerates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = CODEGEN_CONFIG.replace(
        'spec = "spec.yml"', 'spec = "spec.yml"\nspec-source = "v2.json"'
    )
    codegen_project(tmp_path, config)
    vendor = load_spec(SPEC)
    paths = cast(dict[str, dict[str, object]], vendor["paths"])
    del paths["/things/{name}"]["post"]
    paths["/rows"] = paths["/things"]
    (tmp_path / "v2.json").write_text(json.dumps(vendor))

    main([str(tmp_path), "--refresh-spec"])

    assert load_spec((tmp_path / "spec.yml").read_text()) == vendor
    assert not (tmp_path / "spec.yml").read_text().startswith("{")
    assert capsys.readouterr().out == "operationIds changed:\n- postThing\n"
    assert "GET_THINGS" in (tmp_path / "out/operations.py").read_text()


def test_refresh_spec_rejects_a_source_that_is_not_a_spec_and_keeps_the_vendored_one(
    tmp_path: Path,
) -> None:
    vendored = tmp_path / "spec.yml"
    vendored.write_text(SPEC)
    source = tmp_path / "v2.yml"
    source.write_text("paths:\n  /a: {}\n  /a: {}\n")

    with pytest.raises(ValueError, match=r"v2\.yml: the key '/a' repeats"):
        refresh_spec(spec=vendored, source=source)

    assert vendored.read_text() == SPEC


@pytest.mark.parametrize(
    ("source_text", "message"),
    [
        ('{"paths": {"/a": {}, "/a": {}}}', r"v2\.json: the key '/a' repeats"),
        ("{openapi: 3.0.0}", r"v2\.json: the spec is not valid JSON"),
    ],
)
def test_refresh_spec_rejects_a_json_source_that_is_not_a_spec_and_keeps_the_vendored_one(
    tmp_path: Path, source_text: str, message: str
) -> None:
    vendored = tmp_path / "spec.yml"
    vendored.write_text(SPEC)
    source = tmp_path / "v2.json"
    source.write_text(source_text)

    with pytest.raises(ValueError, match=message):
        refresh_spec(spec=vendored, source=source)

    assert vendored.read_text() == SPEC


def test_refresh_spec_repairs_an_empty_vendored_spec(tmp_path: Path) -> None:
    vendored = tmp_path / "spec.yml"
    vendored.write_text("")
    source = tmp_path / "v2.yml"
    source.write_text(SPEC)

    assert "+ getThings" in refresh_spec(spec=vendored, source=source)
    assert vendored.read_text() == SPEC


def test_cli_refresh_spec_needs_a_spec_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_:
        main([str(codegen_project(tmp_path)), "--refresh-spec"])

    assert exit_.value.code == 2
    assert "--refresh-spec needs spec and spec-source" in capsys.readouterr().err


def test_cli_rejects_a_spec_source_without_a_vendored_spec(tmp_path: Path) -> None:
    config = CODEGEN_CONFIG.replace(
        'spec = "spec.yml"', 'spec-url = "https://x"\nspec-source = "y"'
    )

    with pytest.raises(ValidationError, match="spec-source"):
        main([str(codegen_project(tmp_path, config))])


# Two fictional specs of one API that each have a getStatus and an Error schema of their own.
STATUS_SPEC = """
openapi: 3.0.3
info: {title: Fictional {service}, version: "1.0.0"}
paths:
  /statuses/{id}:
    get:
      operationId: getStatus
      parameters:
        - {name: id, in: path, required: true, schema: {type: string}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Status"}
components:
  schemas:
    Status:
      type: object
      properties:
        entries: {type: array, items: {type: string}}
        error: {$ref: "#/components/schemas/Error"}
    Error:
      type: object
      properties:
        {service}Code: {type: string}
"""

# A fictional spec at v1. v2 adds `blocked` to the status enum of the query and the response.
ORDER_V1_SPEC = """
openapi: 3.0.3
info: {title: Fictional Orders, version: "1.0.0"}
paths:
  /orders/{id}:
    get:
      operationId: getOrder
      parameters:
        - {name: id, in: path, required: true, schema: {type: string}}
        - {name: status, in: query, schema: {type: string, enum: [open, closed]}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Order"}
components:
  schemas:
    Order:
      type: object
      properties:
        id: {type: string}
        status: {type: string, enum: [open, closed]}
"""
ORDER_V2_SPEC = ORDER_V1_SPEC.replace("[open, closed]", "[open, closed, blocked]")


def spec_entry(name: str, operation_id: str) -> str:
    return f"""
[tool.mcp-openapi.specs.{name}]
spec = "{name}.yml"
operation-ids = ["{operation_id}"]
operation-module = "mcp_openapi.upstream"
models-module = "{name}.models"
models-output = "out/{name}/models.py"
requests-module = "{name}.requests"
requests-output = "out/{name}/requests.py"
operations-output = "out/{name}/operations.py"
"""


def several_specs_project(tmp_path: Path, specs: dict[str, str], config: str) -> Path:
    for name, text in specs.items():
        (tmp_path / f"{name}.yml").write_text(text)
        (tmp_path / "out" / name).mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(config)
    return tmp_path


def status_project(tmp_path: Path) -> Path:
    return several_specs_project(
        tmp_path,
        {
            "accounts": STATUS_SPEC.replace("{service}", "account"),
            "cards": STATUS_SPEC.replace("{service}", "card"),
        },
        spec_entry("accounts", "getStatus") + spec_entry("cards", "getStatus"),
    )


def test_cli_generates_each_spec_into_modules_of_its_own(tmp_path: Path) -> None:
    main([str(status_project(tmp_path))])

    for service in ("account", "card"):
        out = tmp_path / f"out/{service}s"
        assert f"{service}_code: str | None" in (out / "models.py").read_text()
        operations = (out / "operations.py").read_text()
        assert f"from {service}s.models import Status" in operations
        assert "GET_STATUS = Operation[Status, GetStatusRequest]" in operations
    main([str(tmp_path), "--check"])


def test_cli_check_names_the_stale_output_of_any_spec(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main([str(status_project(tmp_path))])
    stale = tmp_path / "out/cards/models.py"
    stale.write_text(stale.read_text() + "# edited\n")
    capsys.readouterr()

    with pytest.raises(SystemExit) as exit_:
        main([str(tmp_path), "--check"])

    assert exit_.value.code == 1
    report = capsys.readouterr().out
    assert "out/cards/models.py" in report
    assert "out/accounts" not in report


def test_a_spec_at_two_versions_keeps_older_response_enums_open_and_request_enums_closed(
    tmp_path: Path,
) -> None:
    project = several_specs_project(
        tmp_path,
        {"orders_v1": ORDER_V1_SPEC, "orders_v2": ORDER_V2_SPEC},
        spec_entry("orders_v1", "getOrder") + spec_entry("orders_v2", "getOrder"),
    )
    main([str(project)])
    v1, v2 = tmp_path / "out/orders_v1", tmp_path / "out/orders_v2"
    order = generated_model(v1 / "models.py", "Order")
    query = generated_model(v1 / "requests.py", "GetOrderQuery")
    v2_query = generated_model(v2 / "requests.py", "GetOrderQuery")

    assert order.model_validate({"status": "blocked"}).model_dump()["status"] == "blocked"
    with pytest.raises(ValidationError, match="'open' or 'closed'"):
        query.model_validate({"status": "blocked"})
    assert v2_query.model_validate({"status": "blocked"}).model_dump() == {"status": "blocked"}


@pytest.mark.parametrize(
    ("replace", "repeated"),
    [
        (
            ('models-output = "out/cards/models.py"', 'models-output = "out/accounts/models.py"'),
            "out/accounts/models.py",
        ),
        (
            ('requests-module = "cards.requests"', 'requests-module = "accounts.requests"'),
            "accounts.requests",
        ),
        (
            (
                'operations-output = "out/cards/operations.py"',
                'operations-output = "out/cards/models.py"',
            ),
            "out/cards/models.py",
        ),
    ],
)
def test_cli_rejects_specs_that_share_an_output_or_a_module(
    tmp_path: Path, replace: tuple[str, str], repeated: str
) -> None:
    config = (spec_entry("accounts", "getStatus") + spec_entry("cards", "getStatus")).replace(
        *replace
    )
    (tmp_path / "pyproject.toml").write_text(config)

    with pytest.raises(ValidationError, match=rf"repeated: \['{re.escape(repeated)}'\]"):
        main([str(tmp_path)])


def test_cli_rejects_one_spec_keys_beside_named_specs(tmp_path: Path) -> None:
    config = '[tool.mcp-openapi]\nspec = "spec.yml"\n' + spec_entry("cards", "getStatus")
    (tmp_path / "pyproject.toml").write_text(config)

    with pytest.raises(ValidationError, match=r"spec\n  Extra inputs are not permitted"):
        main([str(tmp_path)])


def test_cli_rejects_a_specs_table_without_a_spec(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.mcp-openapi.specs]\n")

    with pytest.raises(ValidationError, match="specs\n  Dictionary should have at least 1 item"):
        main([str(tmp_path)])


LIST_STATUSES = """  /statuses:
    get: {operationId: listStatuses, responses: {}}
"""


def refreshable_project(tmp_path: Path) -> Path:
    project = status_project(tmp_path)
    config = (project / "pyproject.toml").read_text()
    for name in ("accounts", "cards"):
        spec = f'spec = "{name}.yml"'
        config = config.replace(spec, f'{spec}\nspec-source = "{name}-v2.yml"')
        vendored = (project / f"{name}.yml").read_text()
        (project / f"{name}-v2.yml").write_text(
            vendored.replace("paths:\n", f"paths:\n{LIST_STATUSES}")
        )
    (project / "pyproject.toml").write_text(config)
    return project


def test_cli_refresh_spec_with_a_name_refreshes_only_that_spec(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = refreshable_project(tmp_path)

    main([str(project), "--refresh-spec", "cards"])

    assert capsys.readouterr().out == "cards: operationIds changed:\n+ listStatuses\n"
    assert "listStatuses" in (project / "cards.yml").read_text()
    assert "listStatuses" not in (project / "accounts.yml").read_text()


def test_cli_refresh_spec_without_a_name_refreshes_every_spec(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = refreshable_project(tmp_path)

    main([str(project), "--refresh-spec"])

    assert capsys.readouterr().out == (
        "accounts: operationIds changed:\n+ listStatuses\n"
        "cards: operationIds changed:\n+ listStatuses\n"
    )


def test_cli_refresh_spec_rejects_a_name_that_is_not_a_spec(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_:
        main([str(refreshable_project(tmp_path)), "--refresh-spec", "loans"])

    assert exit_.value.code == 2
    assert "has no spec 'loans'" in capsys.readouterr().err


def test_cli_refresh_spec_without_a_name_says_which_specs_it_skips(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = refreshable_project(tmp_path)
    config = (project / "pyproject.toml").read_text()
    (project / "pyproject.toml").write_text(config.replace('spec-source = "cards-v2.yml"\n', ""))

    main([str(project), "--refresh-spec"])

    assert capsys.readouterr().out == (
        "accounts: operationIds changed:\n+ listStatuses\ncards: no spec-source, so not refreshed\n"
    )


def test_cli_refresh_spec_names_the_table_a_spec_source_is_missing_from(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_:
        main([str(status_project(tmp_path)), "--refresh-spec", "cards"])

    assert exit_.value.code == 2
    assert "spec-source in [tool.mcp-openapi.specs.cards]" in capsys.readouterr().err


def test_cli_refresh_spec_with_a_name_needs_named_specs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_:
        main([str(codegen_project(tmp_path)), "--refresh-spec", "../service"])

    assert exit_.value.code == 2
    assert "put the project folder before the flag" in capsys.readouterr().err


def test_cli_rejects_a_spec_without_a_name(tmp_path: Path) -> None:
    config = spec_entry("cards", "getStatus")
    (tmp_path / "pyproject.toml").write_text(config.replace(".specs.cards]", '.specs.""]'))

    with pytest.raises(ValueError, match="every spec in \\[tool.mcp-openapi.specs\\] needs a name"):
        main([str(tmp_path)])


def test_cli_rejects_outputs_that_are_one_file_written_two_ways(tmp_path: Path) -> None:
    config = (spec_entry("accounts", "getStatus") + spec_entry("cards", "getStatus")).replace(
        'models-output = "out/cards/models.py"', 'models-output = "out/../out/accounts/Models.py"'
    )
    (tmp_path / "pyproject.toml").write_text(config)

    with pytest.raises(ValidationError, match=r"repeated: \['out/accounts/models.py'\]"):
        main([str(tmp_path)])


def test_cli_needs_an_mcp_openapi_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'x'\n")

    with pytest.raises(SystemExit) as exit_:
        main([str(tmp_path)])

    assert exit_.value.code == 2
    assert "has no [tool.mcp-openapi] table" in capsys.readouterr().err


def test_cli_names_the_spec_of_an_operation_without_a_request_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    post = """  /statuses/{id}/notes:
    post:
      operationId: postNote
      requestBody: {content: {application/xml: {schema: {type: string}}}}
      responses:
        "200":
          description: ok
          content: {application/json: {schema: {$ref: "#/components/schemas/Status"}}}
"""
    cards = STATUS_SPEC.replace("{service}", "card").replace("paths:\n", f"paths:\n{post}")
    project = several_specs_project(tmp_path, {"cards": cards}, spec_entry("cards", "postNote"))

    main([str(project)])

    assert capsys.readouterr().out.startswith("cards: postNote has no request model")
