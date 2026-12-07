"""Asking the user before the side panel changes, for the clients that can be asked."""

from types import SimpleNamespace
from typing import cast

from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from mcp.server.request_state import InvalidRequestState
from mcp_configs import ElicitationSettings
from mcp_configs import Toggle
from mcp_types import ElicitRequest
from mcp_types import ElicitRequestFormParams
from mcp_types import ElicitResult
from mcp_types import InputRequiredResult
from pydantic import SecretStr
import pytest

from space_config_mcp.mcp.confirmation import confirm_switch
from space_config_mcp.mcp.confirmation import request_digest
from space_config_mcp.mcp.confirmation import request_state_security
from tests.offline_server import fake_elicitation_settings

_MODERN = "2026-07-28"
_HANDSHAKE = "2025-11-25"
_ABOUT = request_digest(space_id="space", content_id="cont_a", fullscreen=None)
_MESSAGE = "Show 'a.html' in the side panel?"


def _ctx(
    *,
    protocol: str | None,
    answer: ElicitResult | None = None,
    state: str | None = None,
) -> Context:
    connection = None if protocol is None else SimpleNamespace(protocol_version=protocol)
    responses = None if answer is None else {"confirm": answer}
    fake = SimpleNamespace(
        request_context=connection, input_responses=responses, request_state=state
    )
    return cast(Context, cast(object, fake))


def _approval(*, approve: bool) -> ElicitResult:
    return ElicitResult(action="accept", content={"approve": approve})


class TestConfirmSwitch:
    def test_asks_a_modern_client_and_binds_the_question_to_the_request(self) -> None:
        decision = confirm_switch(
            _ctx(protocol=_MODERN),
            settings=fake_elicitation_settings(),
            about=_ABOUT,
            message=_MESSAGE,
        )
        assert isinstance(decision, InputRequiredResult)
        assert decision.request_state == _ABOUT
        question = (decision.input_requests or {})["confirm"]
        assert isinstance(question, ElicitRequest)
        assert isinstance(question.params, ElicitRequestFormParams)
        assert question.params.message == _MESSAGE

    def test_proceeds_once_the_user_approves_this_request(self) -> None:
        decision = confirm_switch(
            _ctx(protocol=_MODERN, answer=_approval(approve=True), state=_ABOUT),
            settings=fake_elicitation_settings(),
            about=_ABOUT,
            message=_MESSAGE,
        )
        assert decision == "proceed"

    @pytest.mark.parametrize(
        "answer",
        [
            ElicitResult(action="decline"),
            ElicitResult(action="cancel"),
            ElicitResult(action="accept", content={"approve": False}),
            ElicitResult(action="accept", content={}),
            ElicitResult(action="accept"),
        ],
    )
    def test_declines_unless_the_user_ticks_approve(self, answer: ElicitResult) -> None:
        decision = confirm_switch(
            _ctx(protocol=_MODERN, answer=answer, state=_ABOUT),
            settings=fake_elicitation_settings(),
            about=_ABOUT,
            message=_MESSAGE,
        )
        assert decision == "declined"

    def test_refuses_an_answer_given_for_a_different_request(self) -> None:
        other = request_digest(space_id="space", content_id="cont_b", fullscreen=None)
        with pytest.raises(ToolError, match="different request"):
            confirm_switch(
                _ctx(protocol=_MODERN, answer=_approval(approve=True), state=other),
                settings=fake_elicitation_settings(),
                about=_ABOUT,
                message=_MESSAGE,
            )

    def test_refuses_an_answer_that_arrives_without_its_state(self) -> None:
        with pytest.raises(ToolError, match="different request"):
            confirm_switch(
                _ctx(protocol=_MODERN, answer=_approval(approve=True), state=None),
                settings=fake_elicitation_settings(),
                about=_ABOUT,
                message=_MESSAGE,
            )

    @pytest.mark.parametrize("protocol", [_HANDSHAKE, "2025-06-18", None])
    def test_does_not_ask_a_client_that_cannot_be_asked(self, protocol: str | None) -> None:
        decision = confirm_switch(
            _ctx(protocol=protocol),
            settings=fake_elicitation_settings(),
            about=_ABOUT,
            message=_MESSAGE,
        )
        assert decision == "proceed"

    def test_does_not_ask_when_the_operator_turned_asking_off(self) -> None:
        settings = ElicitationSettings(for_data_modification=Toggle.DISABLED)
        decision = confirm_switch(
            _ctx(protocol=_MODERN), settings=settings, about=_ABOUT, message=_MESSAGE
        )
        assert decision == "proceed"


class TestRequestDigest:
    def test_is_the_same_for_the_same_request(self) -> None:
        assert request_digest(a="x", b=True) == request_digest(b=True, a="x")

    def test_differs_when_any_input_differs(self) -> None:
        base = request_digest(content_id="cont_a", fullscreen=None, clear_file_path=False)
        assert base != request_digest(content_id="cont_b", fullscreen=None, clear_file_path=False)
        assert base != request_digest(content_id="cont_a", fullscreen=True, clear_file_path=False)
        assert base != request_digest(content_id="cont_a", fullscreen=None, clear_file_path=True)


class TestRequestStateSecurity:
    def test_keys_seal_state_that_any_replica_opens(self) -> None:
        settings = ElicitationSettings(request_state_keys=[SecretStr("k" * 32)])
        sealed = request_state_security(settings).codec.seal(b"question")
        assert request_state_security(settings).codec.unseal(sealed) == b"question"

    def test_without_keys_state_stays_with_the_sealing_process(self) -> None:
        settings = ElicitationSettings(request_state_keys=[])
        sealed = request_state_security(settings).codec.seal(b"question")
        with pytest.raises(InvalidRequestState):
            request_state_security(settings).codec.unseal(sealed)
