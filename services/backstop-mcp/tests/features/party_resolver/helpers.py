import asyncio
from collections.abc import Awaitable, Callable
from typing import cast

from fastmcp import Context
from mcp.shared.exceptions import MCPError
from mcp.types import (
    METHOD_NOT_FOUND,
    ClientCapabilities,
    ElicitationCapability,
    ElicitResult,
    InitializeRequestParams,
)
from mcp_elicitation import SKIP_CONFIRMATION_KEY

from backstop_mcp.backstop_client import BackstopClient
from backstop_mcp.features.party_resolver import GetPartyNameQuery, ResolvePartyQuery
from tests.helpers import BASE_URL, collection, credential, resource

__all__ = [
    "BASE_URL",
    "collection",
    "credential",
    "ctx_cancel",
    "ctx_confirm",
    "ctx_decline",
    "ctx_keep",
    "ctx_never_elicit",
    "ctx_no_elicitation_capability",
    "ctx_pick",
    "ctx_skip_confirmation",
    "ctx_stalls",
    "ctx_unsupported",
    "make_get_party_name_query",
    "make_resolve_party_query",
    "resource",
]


def make_get_party_name_query(client: BackstopClient) -> GetPartyNameQuery:
    return GetPartyNameQuery(client=client)


def make_resolve_party_query(client: BackstopClient) -> ResolvePartyQuery:
    return ResolvePartyQuery(client=client, get_party_name_query=make_get_party_name_query(client))


type ElicitFn = Callable[[str, dict[str, object]], Awaitable[ElicitResult]]


class FakeSession:
    """Stands in for the MCP `ServerSession`: the client, its capabilities and `elicit`."""

    def __init__(self, elicit: ElicitFn, *, supports_elicitation: bool) -> None:
        self._elicit: ElicitFn = elicit
        self.client_capabilities: ClientCapabilities = ClientCapabilities(
            elicitation=ElicitationCapability() if supports_elicitation else None
        )
        self.client_params: InitializeRequestParams | None = None

    async def elicit(
        self, *, message: str, requested_schema: dict[str, object], related_request_id: object
    ) -> ElicitResult:
        _ = related_request_id
        return await self._elicit(message, requested_schema)


class FakeRequestContext:
    def __init__(self, session: FakeSession, meta: dict[str, object] | None) -> None:
        self.session: FakeSession = session
        self.meta: dict[str, object] | None = meta
        self.protocol_version: str = "2025-11-25"


class FakeContext:
    """Duck-typed stand-in for a FastMCP `Context` on a 2025-11-25 `tools/call`.

    Covers what `mcp_elicitation` reads: the session, the call's `_meta`, and request state.
    """

    def __init__(
        self,
        elicit: ElicitFn,
        *,
        supports_elicitation: bool = True,
        meta: dict[str, object] | None = None,
    ) -> None:
        self.request_context: FakeRequestContext = FakeRequestContext(
            FakeSession(elicit, supports_elicitation=supports_elicitation), meta
        )
        self.request_id: str = "1"
        self.input_responses: None = None
        self.request_state: None = None
        self._state: dict[str, object] = {}

    @property
    def session(self) -> FakeSession:
        return self.request_context.session

    async def get_state(self, key: str) -> object:
        return self._state.get(key)

    async def set_state(self, key: str, value: object, *, serializable: bool = True) -> None:
        _ = serializable
        self._state[key] = value


def as_context(fake: FakeContext) -> Context:
    return cast("Context", cast("object", fake))


def _accepted(content: dict[str, str | int | float | bool | list[str] | None]) -> ElicitResult:
    return ElicitResult(action="accept", content=content)


def _option_ref(schema: dict[str, object], label: str) -> str:
    """The ref behind the option the person sees as `label` in a `choose_one` form."""
    properties = cast("dict[str, dict[str, list[dict[str, str]]]]", schema["properties"])
    return next(
        option["const"] for option in properties["choice"]["oneOf"] if option["title"] == label
    )


def ctx_pick(label: str) -> Context:
    """The person picks the option labelled `label`."""

    async def elicit(message: str, schema: dict[str, object]) -> ElicitResult:
        _ = message
        return _accepted({"choice": _option_ref(schema, label)})

    return as_context(FakeContext(elicit))


def ctx_confirm(prompts: list[str] | None = None) -> Context:
    """The person agrees, recording each prompt they were shown into `prompts`."""

    async def elicit(message: str, schema: dict[str, object]) -> ElicitResult:
        _ = schema
        if prompts is not None:
            prompts.append(message)
        return _accepted({"answer": "confirm"})

    return as_context(FakeContext(elicit))


def ctx_keep() -> Context:
    """The person picks the decline option of a confirmation."""

    async def elicit(message: str, schema: dict[str, object]) -> ElicitResult:
        _ = message, schema
        return _accepted({"answer": "cancel"})

    return as_context(FakeContext(elicit))


def ctx_decline() -> Context:
    async def elicit(message: str, schema: dict[str, object]) -> ElicitResult:
        _ = message, schema
        return ElicitResult(action="decline")

    return as_context(FakeContext(elicit))


def ctx_cancel() -> Context:
    async def elicit(message: str, schema: dict[str, object]) -> ElicitResult:
        _ = message, schema
        return ElicitResult(action="cancel")

    return as_context(FakeContext(elicit))


def ctx_unsupported() -> Context:
    """A client that advertises elicitation but refuses the request."""

    async def elicit(message: str, schema: dict[str, object]) -> ElicitResult:
        _ = message, schema
        raise MCPError(METHOD_NOT_FOUND, "Method not found")

    return as_context(FakeContext(elicit))


def ctx_stalls() -> Context:
    """A client that accepts the prompt and never answers it.

    This is the shape the production incident took: elicitation is advertised, the request is
    delivered, and no response ever comes back on its own.
    """

    async def elicit(message: str, schema: dict[str, object]) -> ElicitResult:
        _ = message, schema
        await asyncio.Event().wait()
        raise AssertionError("unreachable: the event is never set")

    return as_context(FakeContext(elicit))


def _must_not_elicit(reason: str) -> ElicitFn:
    async def elicit(message: str, schema: dict[str, object]) -> ElicitResult:
        _ = message, schema
        raise AssertionError(reason)

    return elicit


def ctx_no_elicitation_capability() -> Context:
    """A client that never advertised the elicitation capability at initialization."""
    return as_context(
        FakeContext(
            _must_not_elicit("elicit must not be called without the capability"),
            supports_elicitation=False,
        )
    )


def ctx_skip_confirmation() -> Context:
    """MCP Hub already confirmed, so the call carries skip-confirmation."""
    return as_context(
        FakeContext(
            _must_not_elicit("elicit must not be called on a skipped confirmation"),
            meta={SKIP_CONFIRMATION_KEY: True},
        )
    )


def ctx_never_elicit() -> Context:
    return as_context(FakeContext(_must_not_elicit("elicit must not be called")))
