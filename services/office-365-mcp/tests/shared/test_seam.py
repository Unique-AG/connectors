import asyncio
import hashlib
import json
import pathlib
import re
from collections import UserDict
from collections.abc import Mapping
from typing import cast

import pytest
from fastmcp import Client, Context, FastMCP
from fastmcp.client.transports import FastMCPTransport
from fastmcp.exceptions import ToolError
from fastmcp.server.elicitation import AcceptedElicitation, DeclinedElicitation
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools.base import ToolResult
from mcp.shared.exceptions import MCPError, NoBackChannelError
from mcp.types import (
    CONNECTION_CLOSED,
    INTERNAL_ERROR,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    REQUEST_TIMEOUT,
    CallToolRequestParams,
    CreateMessageResult,
    ElicitRequest,
    ElicitRequestFormParams,
    ElicitResult,
    InputRequiredResult,
    TextContent,
)
from mcp.types.version import LATEST_HANDSHAKE_VERSION, LATEST_MODERN_VERSION
from pydantic import BaseModel

from office_365_mcp.graph_client import (
    GraphFailure,
    GraphForbidden,
    GraphNotFound,
    GraphPagingUnending,
    GraphResponseTooLarge,
    GraphThrottled,
    GraphUnavailable,
)
from office_365_mcp.shared.seam import (
    READ_ONLY,
    Advised,
    Confirm,
    Confirmed,
    GraphAdviceMiddleware,
    TokenExchangeFailed,
    ToolAdvice,
    confirmation_digest,
    owner_refused,
    person_confirms,
)

_PERMISSION = "Chat.Read"
_CHANNELS = "ChannelMessage.Read.All"

_TOOL = "read_something"
_ADVICE = GraphAdviceMiddleware({_TOOL: ToolAdvice(permissions=(_PERMISSION,))})

# What `OnBehalfOfCredential.get_token` reports for an unconsented permission, minus its trace ids.
_UNCONSENTED = (
    "AADSTS65001: The user or administrator has not consented to use the application with ID "
    + "'1f2e3d4c-5b6a-7988-9a0b-1c2d3e4f5061'. Send an interactive authorization request for "
    + "this user and resource."
)

_LICENSE_MESSAGE = (
    "Failed to get license information for the user. Ensure user has a valid "
    + "Office365 license assigned to them."
)


def _unlicensed_failure() -> GraphFailure:
    return GraphForbidden(
        "Microsoft Graph returned 403 (Forbidden)",
        status=403,
        code="Forbidden",
        request_id=None,
        reason=_LICENSE_MESSAGE,
    )


_FALLTHROUGH = "because it is a bad request, not an outage or a permission problem"

_ONE_OF_EACH: Mapping[type[GraphFailure], GraphFailure] = {
    GraphThrottled: GraphThrottled(
        "held off", status=429, code=None, request_id=None, retry_after_seconds=2
    ),
    GraphForbidden: GraphForbidden("nope", status=403, code=None, request_id=None),
    GraphNotFound: GraphNotFound("gone", status=404, code=None, request_id=None),
    GraphUnavailable: GraphUnavailable("down", status=503, code=None, request_id=None),
    GraphResponseTooLarge: GraphResponseTooLarge(size=None, limit=10, declared=11),
    GraphPagingUnending: GraphPagingUnending("no end", empty_pages=11),
}


async def _message(
    failure: GraphFailure, *, not_found: str | None = None, forbidden: str | None = None
) -> str:
    advice = GraphAdviceMiddleware(
        {_TOOL: ToolAdvice(permissions=(_PERMISSION,), not_found=not_found, forbidden=forbidden)}
    )
    server: FastMCP[None] = FastMCP("reader", middleware=[advice])

    @server.tool(name=_TOOL, annotations=READ_ONLY)
    def refuse() -> str:
        raise failure

    async with Client(FastMCPTransport(server)) as client:
        with pytest.raises(ToolError) as raised:
            _ = await client.call_tool(_TOOL, {})
    return str(raised.value)


async def _middleware_message(
    delivered: BaseException, advice: GraphAdviceMiddleware = _ADVICE
) -> str:
    async def refuse(context: MiddlewareContext[CallToolRequestParams]) -> ToolResult:
        _ = context
        raise delivered

    context = MiddlewareContext(message=CallToolRequestParams(name=_TOOL, arguments={}))
    with pytest.raises(ToolError) as raised:
        _ = await advice.on_call_tool(context, refuse)
    return str(raised.value)


def _as_fastmcp_delivers_it(failure: BaseException) -> ToolError:
    """fastmcp 4.0.2 wraps a non-`FastMCPError` in a `RuntimeError` naming the parameter
    (`fastmcp/server/dependencies.py:814`), then a `ToolError` (`fastmcp/server/server.py:1555`).
    """
    dependency = RuntimeError(f"Failed to resolve dependency 'client' for {_TOOL}")
    dependency.__cause__ = failure
    delivered = ToolError(f"Error calling tool '{_TOOL}': {dependency}")
    delivered.__cause__ = dependency
    return delivered


async def _token_message(failure: Exception, *permissions: str) -> str:
    return await _middleware_message(
        _as_fastmcp_delivers_it(
            TokenExchangeFailed(permissions=permissions or (_PERMISSION,), cause=failure)
        )
    )


class TestTheTwoRemediesGraphCannotTellApart:
    """401 and 403 are both `GraphForbidden`. One is fixed by the user, the other by an admin."""

    async def test_a_rejected_token_asks_the_user_to_sign_in_again(self) -> None:
        message = await _message(
            GraphForbidden("nope", status=401, code="InvalidAuthenticationToken", request_id=None)
        )

        assert "sign in" in message
        assert _PERMISSION not in message, "a 401 is not a missing-permission problem"

    async def test_a_refusal_blames_this_users_access_before_the_permission(self) -> None:
        """Entra issued a token for the permission before Graph refused, so a missing grant is the
        less likely cause. Without it, the call ends as `TokenExchangeFailed`."""
        message = await _message(
            GraphForbidden("nope", status=403, code="Forbidden", request_id=None)
        )

        no_access = message.index("this user has no access to what this call asked for")
        administrator = message.index("Ask a Microsoft 365 administrator to grant")
        assert no_access < administrator
        assert "no other arguments will succeed" not in message

    async def test_a_refusal_still_names_the_permission_and_who_must_grant_it(self) -> None:
        """Graph never says which permission was missing, so the tool has to."""
        message = await _message(
            GraphForbidden("nope", status=403, code="Authorization_RequestDenied", request_id=None)
        )

        assert _PERMISSION in message
        assert "only if Microsoft 365 refuses every call of this tool" in message

    async def test_the_transcript_tenant_switch_is_neither_of_those_and_says_so(self) -> None:
        """A third remedy behind the same status and outer code, and not a permission at all:
        Graph access to Teams transcripts is a tenant-wide Teams setting, off by default,
        that no app can turn on."""
        message = await _message(
            GraphForbidden(
                "nope",
                status=403,
                code="Forbidden",
                request_id=None,
                inner_code="GraphAccessToTranscriptsDisabled",
            )
        )

        assert "Teams transcripts" in message
        assert "Teams meeting transcripts" not in message
        assert "do not retry" in message
        assert "Teams administrator" in message
        assert "Set-CsTeamsMeetingConfiguration" in message
        assert "sign in again will not change it" in message
        assert _PERMISSION not in message, (
            "no permission is missing, and naming one sends an administrator after nothing"
        )

    async def test_an_ordinary_403_is_still_about_a_permission(self) -> None:
        """Recognition is by inner code and never by status alone."""
        message = await _message(
            GraphForbidden("nope", status=403, code="Forbidden", request_id=None, inner_code="Foo")
        )

        assert _PERMISSION in message
        assert "Teams administrator" not in message


class TestRetryAdvice:
    async def test_throttling_passes_graphs_own_delay_through(self) -> None:
        """`Retry-After` is the documented fastest way out; an eager retry makes it last longer."""
        message = await _message(
            GraphThrottled(
                "slow down",
                status=429,
                code="activityLimitReached",
                request_id=None,
                retry_after_seconds=42.0,
            )
        )

        assert "42 seconds" in message

    async def test_a_5xx_that_named_a_delay_passes_it_on_without_naming_a_cause(self) -> None:
        """`GraphThrottled` is not only 429: a 503 carrying `Retry-After` shares the class because
        the delay is the remedy for both. Only the 429 is rate limiting — calling a 503 that sends
        an operator looking for a quota that was never spent."""
        message = await _message(
            GraphThrottled("busy", status=503, code=None, request_id=None, retry_after_seconds=7.0)
        )

        assert "7 seconds" in message
        assert "Retry after that, not sooner" in message
        assert "Microsoft 365 is rate-limiting this connector" not in message
        assert "Retry once" not in message, "not an outage: Graph said when to come back"

    async def test_throttling_without_a_delay_still_says_not_to_spin(self) -> None:
        message = await _message(
            GraphThrottled(
                "slow down", status=429, code=None, request_id=None, retry_after_seconds=None
            )
        )

        assert "loop" in message
        assert "seconds" not in message, "no invented number when Graph gave no advice"

    async def test_an_outage_is_worth_exactly_one_retry(self) -> None:
        message = await _message(GraphUnavailable("boom", status=503, code=None, request_id=None))

        assert "Retry once" in message

    async def test_an_outage_on_a_tool_with_no_repeatable_hint_says_the_change_can_be_done(
        self,
    ) -> None:
        outage = GraphUnavailable("boom", status=504, code=None, request_id="req-9")
        delivered = ToolError(f"Error calling tool '{_TOOL}': {outage}")
        delivered.__cause__ = outage

        assert await _middleware_message(delivered) == (
            "The connection to Microsoft 365 failed, or Microsoft 365 answered with an internal "
            + "error. As a result, this connector does not know if Microsoft 365 made the change. "
            + "Microsoft 365 can make a change and then give an error. Do not call this tool "
            + "again first. No tool of this deployment can show the change. Before you call this "
            + "tool again, ask the user if the Microsoft 365 app shows the change. "
            + "(HTTP 504, Graph request id req-9)"
        )

    async def test_an_outage_on_a_write_names_the_tools_that_can_show_the_change(self) -> None:
        outage = GraphUnavailable("boom", status=504, code=None, request_id="req-9")
        delivered = ToolError(f"Error calling tool '{_TOOL}': {outage}")
        delivered.__cause__ = outage
        advice = GraphAdviceMiddleware(
            {_TOOL: ToolAdvice(permissions=(_PERMISSION,), shown_by=("read_a", "read_b"))}
        )

        assert await _middleware_message(delivered, advice) == (
            "The connection to Microsoft 365 failed, or Microsoft 365 answered with an internal "
            + "error. As a result, this connector does not know if Microsoft 365 made the change. "
            + "Microsoft 365 can make a change and then give an error. Do not call this tool "
            + "again first. Before you call this tool again, make sure that the change is not "
            + "already there. To see if the change is there, use read_a or read_b. "
            + "(HTTP 504, Graph request id req-9)"
        )

    async def test_a_collection_graph_will_not_end_reaches_the_caller_as_advice(self) -> None:
        """The one failure no request produced: Graph answering page after empty page while still
        advertising more, which `collect_pages` refuses. The count is the only evidence there is."""
        message = await _message(
            GraphPagingUnending("11 empty pages in a row, and Graph says more", empty_pages=11)
        )

        assert "11 pages in a row" in message
        assert "nothing in them" in message
        assert "no other arguments will avoid it" in message, "not a bad-request remedy"
        assert "None" not in message, "no status, no code, nothing invented in their place"

    async def test_a_bad_request_is_not_worth_retrying(self) -> None:
        message = await _message(GraphFailure("bad filter", status=400, code=None, request_id=None))

        assert (
            "If you call this tool again with the same arguments, the call will fail the same way."
            in message
        )

    async def test_a_conflict_names_the_collision_rather_than_a_bad_request(self) -> None:
        """A duplicate notebook or section name comes back as 409; calling that a bad request
        sends the model to fix a request that was well formed."""
        message = await _message(GraphFailure("taken", status=409, code="20117", request_id=None))

        assert "already there" in message
        assert "Change the name" in message
        assert "bad request" not in message

    async def test_a_missing_item_does_not_claim_the_item_does_not_exist(self) -> None:
        """Graph returns 404 both for "no such thing" and for "none of your business"."""
        message = await _message(GraphNotFound("gone", status=404, code=None, request_id=None))

        assert "not allowed to know it exists" in message

    async def test_a_tool_whose_id_came_from_another_tool_can_say_so_instead(self) -> None:
        message = await _message(
            GraphNotFound("gone", status=404, code=None, request_id="req-7"), not_found="Gone."
        )

        assert message == "Gone. (HTTP 404, Graph request id req-7)"

    async def test_it_does_not_replace_the_advice_for_any_other_failure(self) -> None:
        message = await _message(
            GraphForbidden("nope", status=403, code=None, request_id=None), not_found="Gone."
        )

        assert "Gone." not in message
        assert _PERMISSION in message

    async def test_a_tool_can_word_its_own_403_and_keep_the_diagnostics(self) -> None:
        message = await _message(
            GraphForbidden("nope", status=403, code=None, request_id="req-8"), forbidden="Refused."
        )

        assert message == "Refused. (HTTP 403, Graph request id req-8)"
        assert _PERMISSION not in message

    async def test_a_401_still_asks_the_user_to_sign_in_when_the_tool_words_its_403(
        self,
    ) -> None:
        message = await _message(
            GraphForbidden("nope", status=401, code="InvalidAuthenticationToken", request_id=None),
            forbidden="Refused.",
        )

        assert "sign in" in message
        assert "Refused." not in message

    async def test_the_transcript_switch_still_wins_when_the_tool_words_its_403(self) -> None:
        message = await _message(
            GraphForbidden(
                "nope",
                status=403,
                code="Forbidden",
                request_id=None,
                inner_code="GraphAccessToTranscriptsDisabled",
            ),
            forbidden="Refused.",
        )

        assert "Teams administrator" in message
        assert "Refused." not in message

    async def test_an_unlicensed_reader_is_told_to_get_a_license_before_the_tools_own_words(
        self,
    ) -> None:
        message = await _message(
            _unlicensed_failure(),
            forbidden="Refused.",
        )

        assert "license that includes the service this tool uses" in message
        assert "Refused." not in message
        assert "trying again later may work" in message

    async def test_the_403_wording_does_not_replace_the_404_advice(self) -> None:
        message = await _message(
            GraphNotFound("gone", status=404, code=None, request_id=None), forbidden="Refused."
        )

        assert "Refused." not in message


class TestEveryFailureGetsItsOwnRemedy:
    """The fallthrough says Graph rejected a bad request, which is false of a failure that is not
    Graph's verdict, so every subclass needs a branch of its own."""

    async def test_no_subclass_falls_through_to_the_bad_request_sentence(self) -> None:
        assert set(GraphFailure.__subclasses__()) == set(_ONE_OF_EACH), (
            "a new GraphFailure needs a remedy in `_remedy` and a sample here"
        )
        for failure in _ONE_OF_EACH.values():
            assert _FALLTHROUGH not in await _message(failure), type(failure).__name__

    async def test_an_answer_too_large_to_hold_does_not_blame_the_request(self) -> None:
        message = await _message(_ONE_OF_EACH[GraphResponseTooLarge])

        assert "larger than this connector can hold" in message
        assert "The limit is 10 bytes" in message
        assert "do not retry it" in message


_OWNER_ADVICE = "The group that the call named refused this request."
_OWNER_ADVISED = (
    f"{_OWNER_ADVICE} (HTTP 403, Graph error code Authorization_RequestDenied, "
    + "Graph request id req-7)"
)


def _owner_refusal(status: int) -> GraphForbidden:
    return GraphForbidden(
        "nope", status=status, code="Authorization_RequestDenied", request_id="req-7"
    )


class TestARefusalForANamedOwner:
    def test_a_403_for_a_named_owner_raises_the_advice_of_the_tool(self) -> None:
        refusal = _owner_refusal(403)

        with pytest.raises(Advised) as raised, owner_refused(True, _OWNER_ADVICE):
            raise refusal

        assert str(raised.value) == _OWNER_ADVISED
        assert raised.value.__cause__ is refusal

    @pytest.mark.parametrize(
        ("named", "failure"),
        [
            (False, _owner_refusal(403)),
            (True, _owner_refusal(401)),
            (True, GraphNotFound("gone", status=404, code=None, request_id=None)),
            (True, ValueError("not a Graph failure")),
        ],
        ids=["403-no-owner", "401-named-owner", "404-named-owner", "not-graph-named-owner"],
    )
    def test_any_other_failure_passes_through_unchanged(
        self, named: bool, failure: Exception
    ) -> None:
        with pytest.raises(type(failure)) as raised, owner_refused(named, _OWNER_ADVICE):
            raise failure

        assert raised.value is failure

    async def test_the_middleware_hands_the_advice_to_the_caller_unchanged(self) -> None:
        server: FastMCP[None] = FastMCP("reader", middleware=[_ADVICE])

        @server.tool(name=_TOOL, annotations=READ_ONLY)
        def refuse() -> str:
            with owner_refused(True, _OWNER_ADVICE):
                raise _owner_refusal(403)

        async with Client(FastMCPTransport(server)) as client:
            with pytest.raises(ToolError) as raised:
                _ = await client.call_tool(_TOOL, {})

        assert str(raised.value) == _OWNER_ADVISED


class TestDiagnostics:
    async def test_the_graph_request_id_survives(self) -> None:
        """It exists only in that one response, and Microsoft support asks for it first."""
        message = await _message(
            GraphUnavailable("boom", status=500, code="internalError", request_id="req-42")
        )

        assert "HTTP 500" in message
        assert "Graph error code internalError" in message
        assert "Graph request id req-42" in message

    async def test_nothing_is_invented_when_graph_sent_no_evidence(self) -> None:
        message = await _message(
            GraphUnavailable("unreachable", status=None, code=None, request_id=None)
        )

        assert "None" not in message


class TestTheRefusalThatHappensBeforeGraph:
    """A permission nobody consented to fails in the On-Behalf-Of exchange, not in Graph — while
    FastMCP resolves the client the tool is handed, where the default report is "Failed to resolve
    dependency 'client'"."""

    async def test_an_unconsented_permission_names_the_permission_and_the_remedy(self) -> None:
        message = await _token_message(RuntimeError(_UNCONSENTED))

        assert message.count(_PERMISSION) >= 1
        assert "administrator" in message
        assert "grant the delegated permission" in message
        assert "sign in" in message, "consent granted after sign-in needs a new token"
        assert "retrying will not help" in message.lower()

    async def test_it_says_the_call_never_happened(self) -> None:
        message = await _token_message(RuntimeError(_UNCONSENTED))

        assert "never reached Microsoft Graph" in message

    async def test_it_says_nothing_about_resolving_a_dependency(self) -> None:
        """Being the outermost thing to touch the failure is what lets the middleware replace
        FastMCP's report rather than decorate it."""
        message = await _token_message(RuntimeError(_UNCONSENTED))

        assert "resolve dependency" not in message
        assert "dependency 'client'" not in message, "nor the parameter the wrapper names"

    async def test_entras_own_code_survives_for_whoever_has_to_diagnose_it(self) -> None:
        message = await _token_message(RuntimeError(_UNCONSENTED))

        assert "AADSTS65001" in message
        assert "Send an interactive authorization request" not in message, (
            "the model cannot act on Entra's prose, and it is not addressed to this connector"
        )

    async def test_a_failure_entra_never_answered_is_still_actionable(self) -> None:
        """No AADSTS code means the exchange never got as far as Entra: a broken connector, not a
        refused user, and the exception type is the only evidence there is."""
        message = await _token_message(ValueError("no access token available"))

        assert _PERMISSION in message
        assert "AADSTS" not in message, "no code was invented"
        assert "ValueError" in message

    async def test_an_exchange_for_several_permissions_names_them_all(self) -> None:
        """Entra redeems the scopes together and refuses them together, saying no more about which
        one was unconsented than a Graph 403 does. The permissions come off the failure and not the
        middleware's table, which is why this reads two while the table for `_TOOL` holds one."""
        message = await _token_message(RuntimeError(_UNCONSENTED), _PERMISSION, _CHANNELS)

        assert _PERMISSION in message
        assert _CHANNELS in message
        assert "grant the delegated permissions" in message, "plural, or it reads as one of them"
        assert "administrator" in message


_AGREE = "create the event"
_DECLINE = "do not create it"
_NOTHING_HAPPENED = "No event was created."
_QUESTION = "Create 'Pricing review' on 2 March at 14:00 UTC and invite nobody?"


_ABOUT = "5f5c4e19-0d6b-5a2f-9c31-8e7a4b2d1f60"
_ANOTHER_REQUEST = "3a5f9c02-1e4d-5b6a-8c7d-9e0f1a2b3c4d"


class _Era:
    def __init__(self, protocol_version: str) -> None:
        self.protocol_version: str = protocol_version


class _Client:
    """The whole of the `Context` surface `person_confirms` touches.

    `era=None` is a connection with no request context, which the seam treats as not modern.
    """

    def __init__(
        self,
        answer: object = None,
        *,
        era: str | None = None,
        responses: dict[str, object] | None = None,
        state: str | None = None,
    ) -> None:
        self.request_context: _Era | None = None if era is None else _Era(era)
        self.input_responses: dict[str, object] | None = responses
        self.request_state: str | None = state
        self._answer: object = answer

    async def elicit(self, message: str, response_type: object = None) -> object:
        assert message
        assert response_type == [_AGREE, _DECLINE], (
            "the person picks between the two answers the caller named"
        )
        if isinstance(self._answer, BaseException):
            raise self._answer
        return self._answer


def _confirming(client: _Client) -> Confirm:
    """The two types do not overlap, so the cast goes through `object`."""
    return person_confirms(
        cast("Context", cast("object", client)),
        agree=_AGREE,
        decline=_DECLINE,
        nothing_happened=_NOTHING_HAPPENED,
    )


def _confirm_with(answer: object, era: str | None) -> Confirm:
    return _confirming(_Client(answer, era=era))


_CANNOT_BE_ASKED: list[Exception] = [
    MCPError(METHOD_NOT_FOUND, "Method not found"),
    MCPError(INVALID_REQUEST, "Elicitation not supported"),
    NoBackChannelError("elicitation/create"),
]
_CANNOT_BE_ASKED_IDS = ["method-not-found", "elicitation-not-supported", "no-back-channel"]

_NO_ANSWER: list[Exception] = [
    MCPError(REQUEST_TIMEOUT, "Request 'elicitation/create' timed out"),
    MCPError(INTERNAL_ERROR, "the client failed to show the question"),
    MCPError(CONNECTION_CLOSED, "Connection closed"),
    ValueError("Unexpected elicitation action: later"),
]
_NO_ANSWER_IDS = ["timed-out", "client-failed", "connection-closed", "unreadable-answer"]


@pytest.mark.parametrize(
    "era", [None, LATEST_HANDSHAKE_VERSION], ids=["no-request-context", "handshake"]
)
class TestHowAWriteIsPutToAPerson:
    """Both parametrized eras answer inside the call, over `ctx.elicit`.

    The versions come off the SDK, so a future era moves these tests with it.
    """

    async def test_agreeing_answers_with_no_refusal(self, era: str | None) -> None:
        confirm = _confirm_with(AcceptedElicitation(data=_AGREE), era)

        assert await confirm(_QUESTION, _ABOUT) is None

    async def test_declining_refuses_and_says_nothing_happened(self, era: str | None) -> None:
        refusal = await _confirm_with(DeclinedElicitation(), era)(_QUESTION, _ABOUT)

        assert refusal is not None
        assert isinstance(refusal, str)
        assert refusal.startswith(_NOTHING_HAPPENED)
        assert "did not agree" in refusal
        assert "Do not call this tool again" in refusal

    async def test_answering_anything_but_the_agreement_refuses(self, era: str | None) -> None:
        refusal = await _confirm_with(AcceptedElicitation(data=_DECLINE), era)(_QUESTION, _ABOUT)

        assert isinstance(refusal, str) and "did not agree" in refusal

    @pytest.mark.parametrize("failure", _CANNOT_BE_ASKED, ids=_CANNOT_BE_ASKED_IDS)
    async def test_a_client_that_cannot_ask_writes_nothing(
        self, failure: Exception, era: str | None
    ) -> None:
        refusal = await _confirm_with(failure, era)(_QUESTION, _ABOUT)

        assert refusal is not None
        assert isinstance(refusal, str)
        assert refusal.startswith(_NOTHING_HAPPENED)
        assert "does not support elicitation" in refusal
        assert "Do not call this tool again" in refusal

    @pytest.mark.parametrize("failure", _NO_ANSWER, ids=_NO_ANSWER_IDS)
    async def test_a_question_with_no_answer_does_not_blame_the_client(
        self, failure: Exception, era: str | None
    ) -> None:
        refusal = await _confirm_with(failure, era)(_QUESTION, _ABOUT)

        assert isinstance(refusal, str)
        assert refusal.startswith(_NOTHING_HAPPENED)
        assert "no answer" in refusal, refusal
        assert "does not support elicitation" not in refusal
        assert "fail the same way" not in refusal
        assert "Do not call this tool again" in refusal

    async def test_a_cancelled_call_stays_cancelled(self, era: str | None) -> None:
        with pytest.raises(asyncio.CancelledError):
            _ = await _confirm_with(asyncio.CancelledError(), era)(_QUESTION, _ABOUT)

    @pytest.mark.parametrize(
        "answer",
        [
            DeclinedElicitation(),
            AcceptedElicitation(data=_DECLINE),
            MCPError(METHOD_NOT_FOUND, "Method not found"),
            MCPError(REQUEST_TIMEOUT, "Request 'elicitation/create' timed out"),
        ],
        ids=["declined", "another-answer", "cannot-ask", "no-answer"],
    )
    async def test_no_refusal_is_ever_raised(self, answer: object, era: str | None) -> None:
        refusal = await _confirm_with(answer, era)(_QUESTION, _ABOUT)

        assert isinstance(refusal, str) and refusal


_ACCEPTED_AGREEMENT = ElicitResult(action="accept", content={"value": _AGREE})

# Everything a client can send back that is not this request's agreement.
_NOT_AN_AGREEMENT: list[object] = [
    ElicitResult(action="accept", content={"value": _DECLINE}),
    ElicitResult(action="decline"),
    ElicitResult(action="cancel"),
    ElicitResult(action="decline", content={"value": _AGREE}),
    ElicitResult(action="cancel", content={"value": _AGREE}),
    CreateMessageResult(
        role="assistant", content=TextContent(type="text", text=_AGREE), model="a-model"
    ),
]
_NOT_AN_AGREEMENT_IDS = [
    "the-other-answer",
    "declined",
    "cancelled",
    "declined-but-filled-in",
    "cancelled-but-filled-in",
    "another-kind-of-answer",
]

_AN_UNREADABLE_ACCEPT: list[object] = [
    ElicitResult(action="accept", content={}),
    ElicitResult(action="accept", content={"value": "whatever the client felt like"}),
]
_AN_UNREADABLE_ACCEPT_IDS = ["empty-content", "off-schema-content"]


def _modern(*, responses: dict[str, object] | None = None, state: str | None = None) -> Confirm:
    """A 2026-07-28 connection: its `elicit` raises, so a leak back onto the back-channel fails."""
    return _confirming(
        _Client(
            AssertionError("a 2026-07-28 connection has no back-channel to elicit over"),
            era=LATEST_MODERN_VERSION,
            responses=responses,
            state=state,
        )
    )


async def _the_question() -> InputRequiredResult:
    question = await _modern()(_QUESTION, _ABOUT)

    assert isinstance(question, InputRequiredResult)
    return question


def _under_its_own_key(question: InputRequiredResult, answer: object) -> dict[str, object]:
    """A literal key here would let the ask and the answer drift apart unnoticed."""
    assert question.input_requests is not None
    (key,) = question.input_requests
    return {key: answer}


async def _answering(answer: object, *, state: str | None = _ABOUT) -> Confirmed:
    question = await _the_question()

    return await _modern(responses=_under_its_own_key(question, answer), state=state)(
        _QUESTION, _ABOUT
    )


class TestTheEraWithNoBackChannel:
    """No server-to-client channel on this era (SEP-2577), so the question travels as a result."""

    async def test_round_one_answers_with_the_question_bound_to_the_request(self) -> None:
        question = await _the_question()

        assert question.request_state == _ABOUT

    async def test_the_question_carries_the_tools_wording_and_the_two_answers(self) -> None:
        question = await _the_question()

        assert question.input_requests is not None
        (request,) = question.input_requests.values()
        assert isinstance(request, ElicitRequest)
        assert isinstance(request.params, ElicitRequestFormParams)
        assert request.params.message == _QUESTION
        schema = cast(
            "Mapping[str, Mapping[str, Mapping[str, object]]]", request.params.requested_schema
        )
        assert schema["properties"]["value"]["enum"] == [_AGREE, _DECLINE]

    async def test_an_agreement_bound_to_this_request_lets_the_write_happen(self) -> None:
        assert await _answering(_ACCEPTED_AGREEMENT) is None

    @pytest.mark.parametrize("answer", _NOT_AN_AGREEMENT, ids=_NOT_AN_AGREEMENT_IDS)
    async def test_nothing_else_a_client_can_send_is_an_agreement(self, answer: object) -> None:
        refusal = await _answering(answer)

        assert isinstance(refusal, str)
        assert refusal.startswith(_NOTHING_HAPPENED)
        assert "did not agree" in refusal
        assert "Do not call this tool again" in refusal

    @pytest.mark.parametrize("answer", _AN_UNREADABLE_ACCEPT, ids=_AN_UNREADABLE_ACCEPT_IDS)
    async def test_an_accept_that_fails_validation_is_no_answer_and_not_a_decline(
        self, answer: object
    ) -> None:
        refusal = await _answering(answer)

        assert isinstance(refusal, str)
        assert refusal.startswith(_NOTHING_HAPPENED)
        assert "no answer" in refusal
        assert "did not agree" not in refusal
        assert "Do not call this tool again" in refusal

    @pytest.mark.parametrize("state", [None, _ANOTHER_REQUEST], ids=["no-state", "another-id"])
    async def test_an_agreement_bound_to_another_request_authorizes_nothing(
        self, state: str | None
    ) -> None:
        """Round two composes its own draft, so an accept for a different one covers nothing."""
        refusal = await _answering(_ACCEPTED_AGREEMENT, state=state)

        assert isinstance(refusal, str)
        assert refusal.startswith(_NOTHING_HAPPENED)
        assert "given for a different request" in refusal
        assert "Do not call this tool again" in refusal

    async def test_a_client_that_comes_back_with_no_answer_is_asked_again(self) -> None:
        again = await _modern(responses=None, state=_ABOUT)(_QUESTION, _ABOUT)

        assert isinstance(again, InputRequiredResult)
        assert again.request_state == _ABOUT

    async def test_an_agreement_filed_under_another_key_is_not_this_question_answered(
        self,
    ) -> None:
        question = await _modern()(_QUESTION, _ABOUT)
        assert isinstance(question, InputRequiredResult)
        (minted,) = question.input_requests or {}

        again = await _modern(responses={f"not-{minted}": _ACCEPTED_AGREEMENT}, state=_ABOUT)(
            _QUESTION, _ABOUT
        )

        assert isinstance(again, InputRequiredResult)
        assert again.request_state == _ABOUT

    async def test_no_answer_on_this_era_is_ever_raised(self) -> None:
        for answer in _NOT_AN_AGREEMENT:
            assert isinstance(await _answering(answer), str)

        assert isinstance(await _answering(_ACCEPTED_AGREEMENT, state=_ANOTHER_REQUEST), str)
        assert await _answering(_ACCEPTED_AGREEMENT) is None
        assert isinstance(await _modern()(_QUESTION, _ABOUT), InputRequiredResult)


class TestWhatTheMiddlewareLeavesAlone:
    """The middleware words a refusal *or* keeps its hands off it. There is nothing in between."""

    async def test_it_words_a_wrapped_refusal_as_it_words_the_bare_one(self) -> None:
        refusal = GraphForbidden(
            "nope", status=403, code="Authorization_RequestDenied", request_id="req-7"
        )
        delivered = ToolError(f"Error calling tool '{_TOOL}': {refusal}")
        delivered.__cause__ = refusal

        assert await _middleware_message(delivered) == await _message(
            GraphForbidden(
                "nope", status=403, code="Authorization_RequestDenied", request_id="req-7"
            )
        )

    async def test_a_tool_error_about_an_argument_is_not_a_graph_failure(self) -> None:
        refusal = ToolError("teams_read_transcript takes teams:///transcripts/{a}/{b}.")

        assert await _middleware_message(refusal) == str(refusal)


class _Parcel(BaseModel):
    weight: int | None = None
    label: str | None = None


class TestTheAgreementBinding:
    def test_the_same_parts_give_the_same_id(self) -> None:
        first = confirmation_digest("tool", 1, True, _Parcel(weight=3), None)
        second = confirmation_digest("tool", 1, True, _Parcel(weight=3).model_copy(), None)

        assert first == second

    def test_a_change_of_any_part_gives_another_id(self) -> None:
        bound = {
            confirmation_digest("tool", 1, True, _Parcel(weight=3)),
            confirmation_digest("tool", 2, True, _Parcel(weight=3)),
            confirmation_digest("tool", 1, False, _Parcel(weight=3)),
            confirmation_digest("tool", 1, True, _Parcel(label="box")),
            confirmation_digest("other", 1, True, _Parcel(weight=3)),
        }

        assert len(bound) == 5

    def test_a_list_of_names_is_one_part_of_the_id(self) -> None:
        bound = {
            confirmation_digest("tool", []),
            confirmation_digest("tool", ["forward_to"]),
            confirmation_digest("tool", ["forward_to", "delete"]),
            confirmation_digest("tool", ["forward_to"], ["delete"]),
        }

        assert len(bound) == 4

    def test_the_order_of_the_keys_of_a_mapping_does_not_change_the_id(self) -> None:
        assert confirmation_digest("tool", {"a": 1, "b": [2]}) == confirmation_digest(
            "tool", {"b": [2], "a": 1}
        )

    def test_any_mapping_or_sequence_binds_like_the_dict_or_list_it_holds(self) -> None:
        assert confirmation_digest("tool", UserDict({"a": range(2)}), (1, 2)) == (
            confirmation_digest("tool", {"a": [0, 1]}, [1, 2])
        )

    def test_the_id_is_a_sha256_of_the_canonical_parts(self) -> None:
        canonical = json.dumps(["tool", {"weight": 3}], sort_keys=True)

        assert confirmation_digest("tool", _Parcel(weight=3)) == (
            hashlib.sha256(canonical.encode()).hexdigest()
        )


_TOOLS = pathlib.Path(__file__).parents[2] / "src" / "office_365_mcp" / "tools"

_INLINE_DIGEST = re.compile(r"sha256\(\s*json\.dumps")


class TestNoToolSpellsItsOwnAgreementDigest:
    def test_every_tool_binds_an_agreement_through_the_seam(self) -> None:
        sources = sorted(_TOOLS.glob("*.py"))
        spellers = [source.name for source in sources if _INLINE_DIGEST.search(source.read_text())]

        assert sources
        assert spellers == []
