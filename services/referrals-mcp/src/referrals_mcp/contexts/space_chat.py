"""A Unique space asked through a chat of its own, which is the run's only state until it is
deleted.
"""

import asyncio
from datetime import datetime
from datetime import UTC
from http import HTTPStatus
import logging
from typing import Literal

from pydantic import BaseModel
from pydantic import Field

from referrals_mcp.upstream import CreateSpaceChatRequestDtoInput
from referrals_mcp.upstream import CreateSpaceMessageRequestDtoInput
from referrals_mcp.upstream import MessageDto
from referrals_mcp.upstream import SPACE_CONTROLLER_CREATE_CHAT
from referrals_mcp.upstream import SPACE_CONTROLLER_CREATE_MESSAGE
from referrals_mcp.upstream import SPACE_CONTROLLER_DELETE_CHAT
from referrals_mcp.upstream import SPACE_CONTROLLER_GET_ALL_MESSAGES
from referrals_mcp.upstream import SpaceControllerCreateChatRequest
from referrals_mcp.upstream import SpaceControllerCreateMessageRequest
from referrals_mcp.upstream import SpaceControllerDeleteChatPath
from referrals_mcp.upstream import SpaceControllerDeleteChatRequest
from referrals_mcp.upstream import SpaceControllerGetAllMessagesPath
from referrals_mcp.upstream import SpaceControllerGetAllMessagesQuery
from referrals_mcp.upstream import SpaceControllerGetAllMessagesRequest
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
# The API's largest page. The chat holds a question or three and their answers' segments.
_PAGE_SIZE = 1000


async def read_chat(upstream: Upstream, chat_id: str) -> ChatState:
    """Where the chat's latest question stands: how many questions it holds, the steps the
    space has taken in it, and the answer to the latest once the space has settled on one.

    The chat is the job's only state, so a deleted chat (`ChatGoneError`) means the job ended or
    was cleared. A stopped turn, or one that settled without text, raises `SpaceAnswerError`.
    """
    poll = SpaceControllerGetAllMessagesRequest(
        path=SpaceControllerGetAllMessagesPath(chat_id=chat_id),
        query=SpaceControllerGetAllMessagesQuery(take=_PAGE_SIZE, exclude_gpt_request=True),
    )
    try:
        page = await upstream.call(SPACE_CONTROLLER_GET_ALL_MESSAGES, poll)
    except UpstreamError as error:
        if error.status_code == HTTPStatus.NOT_FOUND:
            raise ChatGoneError from None
        raise
    questions = [message for message in page.messages if message.role == "USER"]
    if not questions:
        return ChatState(questions=0, steps=0, answer=None)
    # The API lists a chat's messages oldest first.
    question = questions[-1]
    turn = [message for message in page.messages if _answers(message, question.id)]
    # node-chat marks an aborted or interrupted turn on its question, and an aborted segment on
    # the segment itself.
    if any(m.user_aborted_at is not None or m.turn_interruption_reason for m in [*turn, question]):
        raise SpaceAnswerError("stopped early")
    answer = _settled_answer(turn)
    return ChatState(
        questions=len(questions),
        # Every turn's, so the count only grows when the space is asked to finish its answer.
        steps=sum(m.segment_kind == "PROCESS" for m in page.messages),
        answer=None
        if answer is None
        else SpaceAnswer(
            text=answer.text or "",
            completed_at=_seconds(answer.completed_at),
            sources=[
                Source(number=int(ref.sequence_number), title=ref.name, url=ref.url)
                for ref in sorted(answer.references or [], key=lambda ref: ref.sequence_number)
                if ref.url
            ],
        ),
    )


async def create_chat(upstream: Upstream, question: Question, *, visible: bool) -> str:
    """Opens a chat of the question's space, without asking anything yet, and returns its id.
    `send` asks the question, so the caller can record the chat before its run starts.

    A hidden chat stays out of the run user's chat list, though it can be read by id. Its title
    never names the subject either way. A run needs a chat: the API has no way to run a space
    without one.
    """
    chat = await upstream.call(
        SPACE_CONTROLLER_CREATE_CHAT,
        SpaceControllerCreateChatRequest(
            body=CreateSpaceChatRequestDtoInput(
                assistant_id=question.space_id,
                title=question.title,
                source="AGENT",
                visible=visible,
            )
        ),
    )
    return chat.id


async def send(upstream: Upstream, *, space_id: str, chat_id: str, text: str) -> None:
    """Asks `text` in the chat, after whatever it already holds."""
    _ = await upstream.call(
        SPACE_CONTROLLER_CREATE_MESSAGE,
        SpaceControllerCreateMessageRequest(
            body=CreateSpaceMessageRequestDtoInput(
                assistant_id=space_id,
                chat_id=chat_id,
                text=text,
                auto_approve_elicitation=True,
                # Each request stands alone: the run user's memory is neither read nor written.
                disable_user_memory=True,
            )
        ),
    )


def _answers(message: MessageDto, question_id: str) -> bool:
    """Whether `message` is part of the answer to the question, as node-chat matches a turn."""
    if message.response_turn_id is not None:
        return message.response_turn_id == question_id
    return message.previous_message_id == question_id and message.role == "ASSISTANT"


def _settled_answer(turn: list[MessageDto]) -> MessageDto | None:
    """The message holding the answer once the turn has a settled answer, else None.

    A turn split into segments only counts once it has an answer segment: a turn that stops at
    an approval or a search step keeps the run going until it answers or runs out of time.
    `stoppedStreamingAt` alone is not the end: it is stamped after every streamed step. A segment
    with a negative index is written ahead of the answer and never part of it.
    """
    segments = [m for m in turn if m.segment_index is None or m.segment_index >= 0]
    if not segments or not _turn_settled(segments):
        return None
    answers = [m for m in segments if m.segment_kind == "ANSWER"]
    answer = max(answers or segments, key=_position)
    if not (answer.text or "").strip():
        raise SpaceAnswerError("empty answer")
    return answer


def _turn_settled(segments: list[MessageDto]) -> bool:
    if all(m.segment_kind is None for m in segments):
        return all(m.completed_at is not None for m in segments)
    answers = [m for m in segments if m.segment_kind == "ANSWER"]
    if answers:
        # Settle on the last answer, never on an interim one written between tool phases, and
        # only once no later segment is still open.
        last = max(answers, key=_position)
        last_index = _index(last)
        return last.completed_at is not None and not any(
            _index(m) > last_index and m.completed_at is None and m.stopped_streaming_at is None
            for m in segments
        )
    return False


def _index(message: MessageDto) -> int:
    return -1 if message.segment_index is None else int(message.segment_index)


def _position(message: MessageDto) -> tuple[int, datetime]:
    created_at = message.created_at
    return _index(message), (
        datetime.fromisoformat(created_at) if created_at else datetime.min.replace(tzinfo=UTC)
    )


async def delete_chat(upstream: Upstream, *, chat_id: str, retry_after_seconds: float) -> bool:
    """Deletes the chat, which the API only marks deleted: its retention job redacts it later, and
    only when `DATA_RETENTION_IN_DAYS` is set. Says whether the chat is gone, deleted now or
    before.

    A chat left behind keeps the prompt, so a failed delete is tried once more after
    `retry_after_seconds`, or at once while the run is being cancelled, as at shutdown. A
    failure is logged rather than raised, so it does not hide the run's own result or error.
    """
    log_fields = {"chat_id": chat_id}
    request = SpaceControllerDeleteChatRequest(path=SpaceControllerDeleteChatPath(chat_id=chat_id))
    try:
        _ = await upstream.call(SPACE_CONTROLLER_DELETE_CHAT, request)
        return True
    except UpstreamError as error:
        if error.status_code == HTTPStatus.NOT_FOUND:
            return True
        _LOGGER.warning(
            "A space chat was not deleted, trying again", extra=log_fields, exc_info=True
        )
    except Exception:
        _LOGGER.warning("Could not delete a space chat", extra=log_fields, exc_info=True)
        return False
    cancelled: asyncio.CancelledError | None = None
    task = asyncio.current_task()
    if task is None or task.cancelling() == 0:
        try:
            await asyncio.sleep(retry_after_seconds)
        except asyncio.CancelledError as error:
            cancelled = error
    deleted = False
    try:
        _ = await upstream.call(SPACE_CONTROLLER_DELETE_CHAT, request)
        deleted = True
    except UpstreamError as error:
        deleted = error.status_code == HTTPStatus.NOT_FOUND
        if not deleted:
            _LOGGER.warning("Could not delete a space chat", extra=log_fields, exc_info=True)
    except Exception:
        _LOGGER.warning("Could not delete a space chat", extra=log_fields, exc_info=True)
    if cancelled is not None:
        raise cancelled
    return deleted


class Question(BaseModel):
    """What a job asks a space first, and how long the space may take to answer."""

    space_id: str
    title: str
    text: str
    max_run_seconds: float


class Source(BaseModel):
    """A public source an answer cites."""

    number: int = Field(description="The number the answer cites the source by.")
    title: str = Field(description="The source's title, as the space cited it.")
    url: str = Field(description="Where the source can be opened.")


def _seconds(stamp: str | None) -> float | None:
    """`stamp` in seconds since the epoch, read as UTC without an offset; None for a stamp that
    is not one, which only shows how long a run took and must not fail its job.
    """
    try:
        at = None if stamp is None else datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return None if at is None else (at if at.tzinfo else at.replace(tzinfo=UTC)).timestamp()


class SpaceAnswer(BaseModel):
    """What the space answered, and when it completed the answer in seconds since the epoch."""

    text: str
    sources: list[Source]
    completed_at: float | None = None


class ChatState(BaseModel):
    """The chat's questions so far, the steps the space has taken in it (its process segments,
    such as a search), and the answer to the latest once it is settled.
    """

    questions: int
    steps: int
    answer: SpaceAnswer | None


class ChatGoneError(Exception):
    """The chat no longer exists: it was deleted when its job ended, or cleared."""


# Every way a space can fail to answer, in our own words: the log shows them, so none may quote
# the space or name a person.
type SpaceFailure = Literal[
    "stopped early",
    "empty answer",
    "answered without the skill",
    "failed in the space",
    "answer about another person",
]


class SpaceAnswerError(Exception):
    """The space ran but gave no usable answer."""

    def __init__(self, reason: SpaceFailure) -> None:
        super().__init__(reason)
        self.reason: SpaceFailure = reason
