import asyncio
import logging
from collections.abc import Callable, Coroutine

import httpx2
import pytest
from pydantic import BaseModel, Field, TypeAdapter

from mcp_openapi.lock import LockConfig
from mcp_openapi.openapi import load_spec
from mcp_openapi.upstream import (
    LockTimeoutError,
    NotAllowedError,
    NotFoundOrHiddenError,
    NotSignedInError,
    Operation,
    OperationClient,
    ReadRefusalMessages,
    RedactedErrors,
    RefusalMessages,
    Refusals,
    RefusedError,
    RequestModel,
    UpstreamError,
    error_field,
)

SPEC = """
openapi: 3.0.3
info: {title: t, version: "1"}
paths:
  /customers/{customerId}/orders:
    get:
      operationId: getOrders
      parameters:
        - {name: customerId, in: path, required: true, schema: {type: string}}
        - {name: since, in: query, schema: {type: string}}
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema: {type: array, items: {$ref: "#/components/schemas/Order"}}
  /customers/{customerId}:
    get:
      operationId: getCustomer
      parameters:
        - {name: customerId, in: path, required: true, schema: {type: string}}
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
        total: {type: integer}
"""

BASE_URL = "https://upstream.example/api"
CUSTOMER = "C-4711"
SINCE = "2026-01-02"
ERROR_BODY = {"error": {"message": "Customer C-4711 is closed"}, "owner": "Jane Roe"}
REFUSED_LOG = "The upstream refused an operation to the caller"


class Order(BaseModel):
    total: int


class GetOrdersPath(RequestModel):
    customer_id: str = Field(serialization_alias="customerId")


class GetOrdersQuery(RequestModel):
    since: str | None = Field(default=None, serialization_alias="since")


class GetOrdersRequest(RequestModel):
    path: GetOrdersPath
    query: GetOrdersQuery | None = None


GET_ORDERS: Operation[list[Order], GetOrdersRequest] = Operation(
    "getOrders", TypeAdapter(list[Order])
)
ORDERS = ReadRefusalMessages(upstream="Acme", reads={"getOrders": "order history"})
NOT_SIGNED_IN = (
    "Acme did not accept your sign-in. Sign in again: until then, every call to Acme fails the "
    "same way."
)
NOT_ALLOWED = (
    "Acme did not let you read the order history: your Acme user lacks the right for it. An "
    "administrator of Acme grants it."
)
NOT_FOUND = "Acme has no order history, or your Acme user may not see it."

type Call = Callable[[OperationClient], Coroutine[object, object, object]]


def typed(client: OperationClient) -> Coroutine[object, object, object]:
    request = GetOrdersRequest(
        path=GetOrdersPath(customer_id=CUSTOMER), query=GetOrdersQuery(since=SINCE)
    )
    return client.call(GET_ORDERS, request)


def untyped(client: OperationClient) -> Coroutine[object, object, object]:
    return client.call_untyped(GET_ORDERS, customerId=CUSTOMER, since=SINCE)


def raw(client: OperationClient) -> Coroutine[object, object, object]:
    return client.call_raw("GET", f"/customers/{CUSTOMER}/orders", TypeAdapter(list[Order]))


def client_for(
    handler: Callable[[httpx2.Request], httpx2.Response],
    *,
    refusals: Refusals | None = None,
    redacted_errors: RedactedErrors | None = None,
    lock_config: LockConfig | None = None,
) -> OperationClient:
    http = httpx2.AsyncClient(base_url=BASE_URL, transport=httpx2.MockTransport(handler))
    return OperationClient(
        load_spec(SPEC),
        http,
        refusals=refusals,
        redacted_errors=redacted_errors,
        lock_config=lock_config,
    )


def answering(
    status: int, body: object = ERROR_BODY
) -> Callable[[httpx2.Request], httpx2.Response]:
    return lambda _: httpx2.Response(status, json=body)


def failure(call: Call, client: OperationClient) -> UpstreamError:
    with pytest.raises(UpstreamError) as raised:
        asyncio.run(call(client))
    return raised.value


def assert_reveals_nothing(text: str) -> None:
    """Neither the filled path nor the query, the base URL or anything of the error body."""
    for revealed in (CUSTOMER, SINCE, BASE_URL, "upstream.example", "closed", "Jane Roe"):
        assert revealed not in text


@pytest.mark.parametrize("call", [typed, untyped])
@pytest.mark.parametrize(
    ("status", "error_type", "message"),
    [
        (401, NotSignedInError, NOT_SIGNED_IN),
        (403, NotAllowedError, NOT_ALLOWED),
        (404, NotFoundOrHiddenError, NOT_FOUND),
    ],
)
def test_a_refused_operation_fails_with_its_refusal_and_reveals_nothing_of_the_call(
    *, call: Call, status: int, error_type: type[RefusedError], message: str
) -> None:
    client = client_for(answering(status), refusals=Refusals(service="orders", messages=ORDERS))

    error = failure(call, client)

    assert type(error) is error_type
    assert isinstance(error, RefusedError)
    assert (str(error), error.status_code, error.operation_id) == (message, status, "getOrders")
    assert error.__cause__ is None
    assert error.__suppress_context__
    assert_reveals_nothing(str(error))


def test_a_refusal_logs_one_warning_with_the_service_operation_and_status(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = client_for(answering(403), refusals=Refusals(service="orders", messages=ORDERS))

    with caplog.at_level(logging.WARNING):
        failure(untyped, client)

    [refused] = caplog.records
    assert (refused.levelno, refused.getMessage()) == (logging.WARNING, REFUSED_LOG)
    logged = vars(refused)
    assert (logged["service"], logged["operation_id"], logged["status"]) == (
        "orders",
        "getOrders",
        403,
    )
    assert_reveals_nothing(str(logged))


def test_another_failure_status_is_no_refusal_and_logs_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = client_for(answering(500), refusals=Refusals(service="orders", messages=ORDERS))

    with caplog.at_level(logging.WARNING):
        error = failure(untyped, client)

    assert not isinstance(error, RefusedError)
    assert error.status_code == 500
    assert not caplog.records


def test_a_refusal_status_is_a_plain_upstream_error_without_refusals() -> None:
    error = failure(untyped, client_for(answering(403)))

    assert not isinstance(error, RefusedError)
    assert error.status_code == 403


def test_call_raw_has_no_operation_to_refuse() -> None:
    client = client_for(answering(403), refusals=Refusals(service="orders", messages=ORDERS))

    error = failure(raw, client)

    assert not isinstance(error, RefusedError)
    assert error.status_code == 403


def test_a_service_words_its_refusals_itself() -> None:
    class Worded:
        def not_signed_in(self, operation_id: str, /) -> str:
            return f"sign in again ({operation_id})"

        def not_allowed(self, operation_id: str, /) -> str:
            return f"not allowed ({operation_id})"

        def not_found(self, operation_id: str, /) -> str:
            return f"nothing there ({operation_id})"

    assert isinstance(Worded(), RefusalMessages)
    client = client_for(answering(404), refusals=Refusals(service="orders", messages=Worded()))

    assert str(failure(untyped, client)) == "nothing there (getOrders)"


def test_an_operation_the_messages_do_not_name_is_this_call() -> None:
    messages = ReadRefusalMessages(upstream="Acme")

    assert messages.not_allowed("getCustomer") == (
        "Acme did not let you make this call: your Acme user lacks the right for it. An "
        "administrator of Acme grants it."
    )
    assert messages.not_found("getCustomer") == (
        "Acme has no answer to this call, or your Acme user may not see it."
    )


@pytest.mark.parametrize("call", [typed, untyped])
def test_a_redacted_error_names_the_path_template_and_the_status_only(call: Call) -> None:
    client = client_for(answering(500), redacted_errors=RedactedErrors())

    error = failure(call, client)

    assert str(error) == "500 Internal Server Error for GET /customers/{customerId}/orders"
    assert error.status_code == 500
    assert isinstance(error.__cause__, httpx2.HTTPStatusError)


def test_a_redacted_error_adds_the_message_of_a_known_error_field() -> None:
    redacted = RedactedErrors(detail=error_field("detail", "error.message"))
    client = client_for(
        answering(409, {"error": {"message": "Order  is\nlocked"}}), redacted_errors=redacted
    )

    assert str(failure(untyped, client)) == (
        "409 Conflict for GET /customers/{customerId}/orders: Order is locked"
    )


def test_a_redacted_error_cuts_the_message_of_its_error_field_at_200_characters() -> None:
    redacted = RedactedErrors(detail=error_field("detail"))
    client = client_for(answering(400, {"detail": "x" * 500}), redacted_errors=redacted)

    message = str(failure(untyped, client))

    assert message.endswith(": " + "x" * 200)


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(400, text="<html>Customer C-4711</html>"),
        httpx2.Response(400, json={"detail": 7, "error": {"message": "  "}}),
        httpx2.Response(400, json=["detail"]),
        httpx2.Response(400),
    ],
)
def test_a_redacted_error_without_a_known_error_field_has_no_message(
    response: httpx2.Response,
) -> None:
    redacted = RedactedErrors(detail=error_field("detail", "error.message"))
    client = client_for(lambda _: response, redacted_errors=redacted)

    assert str(failure(untyped, client)) == "400 Bad Request for GET /customers/{customerId}/orders"


def test_a_redacted_error_of_call_raw_names_only_the_method() -> None:
    client = client_for(answering(500), redacted_errors=RedactedErrors())

    assert str(failure(raw, client)) == "500 Internal Server Error for GET"


def test_a_redacted_transport_error_names_its_type_and_the_path_template() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(f"cannot reach {request.url}", request=request)

    error = failure(untyped, client_for(refuse, redacted_errors=RedactedErrors()))

    assert str(error) == "ConnectError for GET /customers/{customerId}/orders"
    assert error.status_code is None


def test_a_redacted_pool_timeout_names_the_path_template() -> None:
    def exhausted(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.PoolTimeout("", request=request)

    error = failure(untyped, client_for(exhausted, redacted_errors=RedactedErrors()))

    assert str(error).startswith(
        "No free connection to the upstream for GET /customers/{customerId}/orders: "
    )
    assert_reveals_nothing(str(error))


def test_a_redacted_lock_timeout_names_the_path_template() -> None:
    class NeverFree:
        def hold(self, _request: httpx2.Request) -> NeverFree:
            return self

        async def __aenter__(self) -> None:
            await asyncio.Event().wait()

        async def __aexit__(self, *_: object) -> None:
            return None

    lock = LockConfig(lock=NeverFree(), acquire_timeout_seconds=0.01)
    client = client_for(answering(200, []), redacted_errors=RedactedErrors(), lock_config=lock)

    error = failure(untyped, client)

    assert type(error) is LockTimeoutError
    assert str(error) == "No lock acquired within 0.01s for GET /customers/{customerId}/orders"


def test_a_refusal_comes_before_redaction() -> None:
    client = client_for(
        answering(404),
        refusals=Refusals(service="orders", messages=ORDERS),
        redacted_errors=RedactedErrors(detail=error_field("error.message")),
    )

    error = failure(untyped, client)

    assert type(error) is NotFoundOrHiddenError
    assert str(error) == NOT_FOUND
