import asyncio
from datetime import datetime
from datetime import UTC
import logging

from pydantic import BaseModel
from pydantic import Field

from public_sources_mcp.contexts.reports.prompt import build_prompt
from public_sources_mcp.contexts.reports.prompt import Subject
from public_sources_mcp.upstream import CreateSpaceChatRequestDtoInput
from public_sources_mcp.upstream import CreateSpaceMessageRequestDtoInput
from public_sources_mcp.upstream import MessageDto
from public_sources_mcp.upstream import SPACE_CONTROLLER_CREATE_CHAT
from public_sources_mcp.upstream import SPACE_CONTROLLER_CREATE_MESSAGE
from public_sources_mcp.upstream import SPACE_CONTROLLER_DELETE_CHAT
from public_sources_mcp.upstream import SPACE_CONTROLLER_GET_ALL_MESSAGES
from public_sources_mcp.upstream import SpaceControllerCreateChatRequest
from public_sources_mcp.upstream import SpaceControllerCreateMessageRequest
from public_sources_mcp.upstream import SpaceControllerDeleteChatPath
from public_sources_mcp.upstream import SpaceControllerDeleteChatRequest
from public_sources_mcp.upstream import SpaceControllerGetAllMessagesPath
from public_sources_mcp.upstream import SpaceControllerGetAllMessagesQuery
from public_sources_mcp.upstream import SpaceControllerGetAllMessagesRequest
from public_sources_mcp.upstream import Upstream
from public_sources_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
# The chat is hidden and deleted after the run, but its title must still never name the subject.
_CHAT_TITLE = "Public sources report"
# The API's largest page. The chat holds this one question and its answer's segments.
_PAGE_SIZE = 1000
# Polls that may fail in a row, for example while unique-api restarts, before the run gives up.
_MAX_FAILED_POLLS = 3


async def run_report(
    *,
    job_id: str,
    upstream: Upstream,
    space_id: str,
    subject: Subject,
    poll_interval_seconds: float,
    max_run_seconds: float,
) -> Report:
    """Runs the prompt for `subject` in the space, in a hidden chat that is deleted afterwards
    whatever happens, and returns the space's answer.

    A run needs a chat: the API has no way to run a space without one. `max_run_seconds` bounds
    the run but not the chat's deletion. `job_id` only goes on log lines.
    """
    log_fields = {"job_id": job_id}
    chat = await upstream.call(
        SPACE_CONTROLLER_CREATE_CHAT,
        SpaceControllerCreateChatRequest(
            body=CreateSpaceChatRequestDtoInput(
                assistant_id=space_id, title=_CHAT_TITLE, source="AGENT", visible=False
            )
        ),
    )
    try:
        async with asyncio.timeout(max_run_seconds):
            answer = await _ask(
                log_fields={**log_fields, "chat_id": chat.id},
                upstream=upstream,
                space_id=space_id,
                chat_id=chat.id,
                subject=subject,
                poll_interval_seconds=poll_interval_seconds,
            )
    except TimeoutError:
        raise ReportFailedError("The space did not finish the report in time.") from None
    finally:
        await _delete_chat(
            log_fields={**log_fields, "chat_id": chat.id},
            upstream=upstream,
            chat_id=chat.id,
            retry_after_seconds=poll_interval_seconds,
        )
    return Report(
        text=answer.text or "",
        sources=[
            Source(number=int(reference.sequence_number), title=reference.name, url=reference.url)
            for reference in sorted(answer.references or [], key=lambda ref: ref.sequence_number)
            if reference.url
        ],
    )


async def _ask(
    *,
    log_fields: dict[str, str],
    upstream: Upstream,
    space_id: str,
    chat_id: str,
    subject: Subject,
    poll_interval_seconds: float,
) -> MessageDto:
    question = await upstream.call(
        SPACE_CONTROLLER_CREATE_MESSAGE,
        SpaceControllerCreateMessageRequest(
            body=CreateSpaceMessageRequestDtoInput(
                assistant_id=space_id,
                chat_id=chat_id,
                text=build_prompt(subject),
                auto_approve_elicitation=True,
                # Each report stands alone: the run user's memory is neither read nor written.
                disable_user_memory=True,
            )
        ),
    )
    poll = SpaceControllerGetAllMessagesRequest(
        path=SpaceControllerGetAllMessagesPath(chat_id=chat_id),
        query=SpaceControllerGetAllMessagesQuery(take=_PAGE_SIZE, exclude_gpt_request=True),
    )
    failed_polls = 0
    while True:
        await asyncio.sleep(poll_interval_seconds)
        try:
            page = await upstream.call(SPACE_CONTROLLER_GET_ALL_MESSAGES, poll)
        except UpstreamError:
            failed_polls += 1
            if failed_polls >= _MAX_FAILED_POLLS:
                raise
            _LOGGER.warning("A poll for a report failed", extra=log_fields, exc_info=True)
            continue
        failed_polls = 0
        turn = [message for message in page.messages if _answers(message, question.id)]
        # node-chat marks an aborted or interrupted turn on its question, and an aborted segment
        # on the segment itself.
        marked = [*turn, *(message for message in page.messages if message.id == question.id)]
        if any(m.user_aborted_at is not None or m.turn_interruption_reason for m in marked):
            raise ReportFailedError("The space stopped before it finished the report.")
        answer = _settled_answer(turn)
        if answer is not None:
            return answer


def _answers(message: MessageDto, question_id: str) -> bool:
    """Whether `message` is part of the answer to the question, as node-chat matches a turn."""
    if message.response_turn_id is not None:
        return message.response_turn_id == question_id
    return message.previous_message_id == question_id and message.role == "ASSISTANT"


def _settled_answer(turn: list[MessageDto]) -> MessageDto | None:
    """The message holding the answer once the whole turn has settled, else None.

    It follows node-chat's own rule (`isAssistantTurnReadyForSync` and
    `selectPrimaryAssistantSegment`). `stoppedStreamingAt` alone is not the end: it is stamped
    after every streamed step. A segment with a negative index is written ahead of the answer and
    never part of it.
    """
    segments = [m for m in turn if m.segment_index is None or m.segment_index >= 0]
    if not segments or not _turn_settled(segments):
        return None
    answers = [m for m in segments if m.segment_kind == "ANSWER"]
    answer = max(answers or segments, key=_position)
    if not (answer.text or "").strip():
        raise ReportFailedError("The space finished without writing a report.")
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
    if len(segments) == 1:
        return segments[0].completed_at is not None
    elicitation = next((m for m in segments if m.segment_kind == "ELICITATION"), None)
    if elicitation is None or elicitation.completed_at is None:
        return False
    return all(
        m.completed_at is not None or m.stopped_streaming_at is not None
        for m in segments
        if m.segment_kind != "ELICITATION"
    )


def _index(message: MessageDto) -> int:
    return -1 if message.segment_index is None else int(message.segment_index)


def _position(message: MessageDto) -> tuple[int, datetime]:
    created_at = message.created_at
    return _index(message), (
        datetime.fromisoformat(created_at) if created_at else datetime.min.replace(tzinfo=UTC)
    )


async def _delete_chat(
    *, log_fields: dict[str, str], upstream: Upstream, chat_id: str, retry_after_seconds: float
) -> None:
    """Deletes the chat, which the API only marks deleted until its retention job removes it.

    A chat left behind keeps the prompt, so a failed delete is tried once more after
    `retry_after_seconds`, or at once while the report is being cancelled, as at shutdown. A
    failure is logged rather than raised, so it does not hide the run's own result or error.
    """
    request = SpaceControllerDeleteChatRequest(path=SpaceControllerDeleteChatPath(chat_id=chat_id))
    try:
        _ = await upstream.call(SPACE_CONTROLLER_DELETE_CHAT, request)
        return
    except UpstreamError:
        _LOGGER.warning(
            "A report's chat was not deleted, trying again", extra=log_fields, exc_info=True
        )
    except Exception:
        _LOGGER.warning("Could not delete a report's chat", extra=log_fields, exc_info=True)
        return
    cancelled: asyncio.CancelledError | None = None
    task = asyncio.current_task()
    if task is None or task.cancelling() == 0:
        try:
            await asyncio.sleep(retry_after_seconds)
        except asyncio.CancelledError as error:
            cancelled = error
    try:
        _ = await upstream.call(SPACE_CONTROLLER_DELETE_CHAT, request)
    except Exception:
        _LOGGER.warning("Could not delete a report's chat", extra=log_fields, exc_info=True)
    if cancelled is not None:
        raise cancelled


class Source(BaseModel):
    """A public source the report cites."""

    number: int = Field(description="The number the report cites the source by.")
    title: str = Field(description="The source's title, as the space cited it.")
    url: str = Field(description="Where the source can be opened.")


class Report(BaseModel):
    """What the space answered."""

    text: str = Field(
        description="The report in Markdown, with its own source annex and search query log."
    )
    sources: list[Source] = Field(
        description=(
            "The sources the space cited with a link, by number. A source without a link, such "
            "as an uploaded file, is left out, so numbers may be missing."
        )
    )


class ReportFailedError(Exception):
    """The space ran but gave no usable report."""
