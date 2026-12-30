import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from datetime import UTC
from http import HTTPStatus
import logging
import time
from typing import Literal

import anyio
from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.spaces.settings import SpaceSettings
from unique_workspace_mcp.upstream import Chat
from unique_workspace_mcp.upstream import Message
from unique_workspace_mcp.upstream import MessagePage
from unique_workspace_mcp.upstream import SentMessage
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError

type OnProgress = Callable[[int, str], Awaitable[None]]

_LOGGER = logging.getLogger(__name__)
_CHAT = TypeAdapter(Chat)
_SENT = TypeAdapter(SentMessage)
_MESSAGES = TypeAdapter(MessagePage)
# The API's largest page. It lists the oldest first.
_PAGE_SIZE = 1000
_LONGEST_TITLE = 80
_LONGEST_NOTE = 200
_MOST_FAILED_READS = 5
_STOP_SECONDS = 10


async def ask(
    upstream: Upstream,
    *,
    space_id: str,
    message: str,
    chat_id: str | None,
    settings: SpaceSettings,
) -> Question:
    """Sends `message` to the space, in a new chat unless one is given."""
    if chat_id is None:
        opened = await upstream.request(
            "POST",
            "/space/chat",
            _CHAT,
            json={
                "assistantId": space_id,
                "title": " ".join(message.split())[:_LONGEST_TITLE],
                "source": "AGENT",
                "visible": settings.chats_visible,
            },
        )
        chat_id = opened.id
    sending = asyncio.ensure_future(
        upstream.request(
            "POST",
            "/space/message",
            _SENT,
            json={
                "chatId": chat_id,
                "assistantId": space_id,
                "text": message,
                "autoApproveElicitation": settings.auto_approve,
            },
        )
    )
    try:
        sent = await asyncio.shield(sending)
    except asyncio.CancelledError:
        # Unique may have the message already, and only its answer names what to stop.
        with anyio.move_on_after(_STOP_SECONDS, shield=True):
            try:
                sent = await sending
            except UpstreamError:
                _LOGGER.warning("A cancelled message was not sent", exc_info=True)
            else:
                await stop(upstream, Question(chat_id=chat_id, message_id=sent.id))
        raise
    return Question(chat_id=chat_id, message_id=sent.id)


async def wait_for_answer(
    upstream: Upstream,
    chat_id: str,
    message_id: str | None,
    *,
    seconds: float,
    poll_seconds: float,
    on_progress: OnProgress,
) -> SpaceReply:
    """The answer to the message, or where the space stands with it after `seconds`. Without a
    `message_id`, the chat's latest message.
    """
    started = time.monotonic()
    failed_reads = 0
    turn = Turn(question_id=None, steps=0, note=None, answer=None)
    while True:
        try:
            turn = await _read_turn(upstream, chat_id, message_id)
            failed_reads = 0
        except UpstreamError as error:
            failed_reads += 1
            if error.is_lasting or failed_reads == _MOST_FAILED_READS:
                raise
        waited = time.monotonic() - started
        reply = _reply(turn, chat_id=chat_id, message_id=message_id)
        if reply.status == "done":
            return reply
        await on_progress(int(waited), _progress_note(turn, int(waited)))
        if waited >= seconds:
            return reply
        await asyncio.sleep(poll_seconds)


async def look_at(
    upstream: Upstream, question: Question, *, waited: float
) -> tuple[SpaceReply, str]:
    """Where the space stands with the question right now, and a note on its progress."""
    turn = await _read_turn(upstream, question.chat_id, question.message_id)
    reply = _reply(turn, chat_id=question.chat_id, message_id=question.message_id)
    return reply, _progress_note(turn, int(waited))


async def stop(upstream: Upstream, question: Question) -> None:
    """Asks Unique to stop the space's work on the question, even while the caller is cancelled. A
    failure is logged, not raised: it must not hide why the work was stopped.
    """
    chat_id, message_id = question.chat_id, question.message_id
    with anyio.move_on_after(_STOP_SECONDS, shield=True) as limit:
        try:
            if (await _read_turn(upstream, chat_id, message_id)).answer is None:
                _ = await upstream.request(
                    "POST", f"/message/{message_id}/stop", _SENT, json={"chatId": chat_id}
                )
        except UpstreamError, SpaceAnswerError:
            _LOGGER.warning("Could not stop a space", extra={"chat_id": chat_id}, exc_info=True)
    if limit.cancelled_caught:
        _LOGGER.warning("Could not stop a space in time", extra={"chat_id": chat_id})


async def _read_turn(upstream: Upstream, chat_id: str, message_id: str | None) -> Turn:
    messages = await _messages(upstream, chat_id)
    questions = [
        message
        for message in messages
        if message.role == "USER" and message_id in {None, message.id}
    ]
    if not questions:
        return Turn(question_id=None, steps=0, note=None, answer=None)
    question = questions[-1]
    parts = [message for message in messages if _answers(message, question.id)]
    turn = [*parts, question]
    if any(part.user_aborted_at is not None for part in turn):
        raise SpaceStoppedError("The space was stopped before it finished its answer.")
    if any(part.turn_interruption_reason for part in turn):
        raise SpaceAnswerError("The space was interrupted before it finished its answer.")
    steps = [part for part in parts if part.segment_kind == "PROCESS"]
    notes = [part.text for part in sorted(steps, key=_position) if (part.text or "").strip()]
    return Turn(
        question_id=question.id,
        steps=len(steps),
        note=notes[-1] if notes else None,
        answer=_settled_answer(parts),
    )


async def _messages(upstream: Upstream, chat_id: str) -> list[Message]:
    messages: list[Message] = []
    while True:
        try:
            page = await upstream.request(
                "GET",
                f"/space/chat/{chat_id}/messages",
                _MESSAGES,
                params={"take": _PAGE_SIZE, "skip": len(messages), "excludeGptRequest": True},
            )
        except UpstreamError as error:
            if error.status_code == HTTPStatus.NOT_FOUND:
                raise SpaceAnswerError(f"There is no chat {chat_id}.") from None
            raise
        messages += page.messages
        if len(page.messages) < _PAGE_SIZE:
            return messages


def _reply(turn: Turn, *, chat_id: str, message_id: str | None) -> SpaceReply:
    return SpaceReply(
        status="running" if turn.answer is None else "done",
        chat_id=chat_id,
        message_id=message_id or turn.question_id,
        answer=None if turn.answer is None else turn.answer.text,
        sources=[] if turn.answer is None else _sources(turn.answer),
        steps=turn.steps,
    )


def _progress_note(turn: Turn, waited: int) -> str:
    counted = f"{turn.steps} {'step' if turn.steps == 1 else 'steps'}, {waited} s"
    if turn.note is None:
        return f"The space is working ({counted})."
    return f"{' '.join(turn.note.split())[:_LONGEST_NOTE]} ({counted})"


def _answers(message: Message, question_id: str) -> bool:
    if message.response_turn_id is not None:
        return message.response_turn_id == question_id
    return message.previous_message_id == question_id and message.role == "ASSISTANT"


def _settled_answer(parts: list[Message]) -> Message | None:
    """The message holding the answer once the space is done, else None.

    `stoppedStreamingAt` alone is not the end: it is stamped after every streamed step. A segment
    with a negative index is written ahead of the answer and never part of it.
    """
    segments = [part for part in parts if part.segment_index is None or part.segment_index >= 0]
    if not segments or not _settled(segments):
        return None
    answers = [part for part in segments if part.segment_kind == "ANSWER"]
    answer = max(answers or segments, key=_position)
    if not (answer.text or "").strip():
        raise SpaceAnswerError("The space finished without writing an answer.")
    return answer


def _settled(segments: list[Message]) -> bool:
    if all(segment.segment_kind is None for segment in segments):
        return all(segment.completed_at is not None for segment in segments)
    answers = [segment for segment in segments if segment.segment_kind == "ANSWER"]
    if not answers:
        return False
    # The last answer, never one written between two steps, and only with no later step open.
    last = max(answers, key=_position)
    return last.completed_at is not None and not any(
        _index(segment) > _index(last)
        and segment.completed_at is None
        and segment.stopped_streaming_at is None
        for segment in segments
    )


def _index(message: Message) -> float:
    return -1 if message.segment_index is None else message.segment_index


def _position(message: Message) -> tuple[float, datetime]:
    return _index(message), message.created_at or datetime.min.replace(tzinfo=UTC)


def _sources(answer: Message) -> list[Source]:
    return [
        Source(number=int(reference.sequence_number), title=reference.name, url=reference.url)
        for reference in sorted(answer.references or [], key=lambda item: item.sequence_number)
    ]


class Question(BaseModel):
    """A message sent to a space, and the chat it is in."""

    chat_id: str
    message_id: str


class Turn(BaseModel):
    """A message of the chat and how far the space is with it."""

    question_id: str | None
    steps: int
    note: str | None
    answer: Message | None


class Source(BaseModel):
    """A source the answer cites."""

    number: int = Field(description="The number the answer cites it by.")
    title: str = Field(description="Its title.")
    url: str | None = Field(description="Where it can be opened. Null when it has no address.")


class SpaceReply(BaseModel):
    """What a space answered, or where to look for its answer."""

    status: Literal["done", "running"] = Field(
        description="`done` with the answer. `running` when the space is still working: call "
        "get_space_answer with chat_id and message_id until it is done."
    )
    chat_id: str = Field(
        description="The chat in Unique. Pass it with the next message to the same space to go on "
        "in the same conversation."
    )
    message_id: str | None = Field(description="The message this is the answer to.")
    answer: str | None = Field(description="The space's answer. Null while it is running.")
    sources: list[Source] = Field(description="The sources the answer cites.")
    steps: int = Field(description="How many steps, such as a search, the space took so far.")


class SpaceAnswerError(Exception):
    """The space gave no usable answer."""


class SpaceStoppedError(SpaceAnswerError):
    """The user stopped the space, in Unique or by cancelling the task."""
