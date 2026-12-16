import asyncio
from collections.abc import Awaitable, Callable
from http import HTTPStatus
import logging
import time
from typing import Final, Literal, NoReturn
import weakref

from opentelemetry import trace
from pydantic import BaseModel
from pydantic import Field
from pydantic import ValidationError

from referrals_mcp.contexts.jobs.handles import Handles
from referrals_mcp.contexts.jobs.handles import JobRequest
from referrals_mcp.contexts.jobs.handles import JobState
from referrals_mcp.contexts.jobs.handles import ResearchPerson
from referrals_mcp.contexts.jobs.settings import JobSettings
from referrals_mcp.contexts.networks import ask_network
from referrals_mcp.contexts.networks import follow_up
from referrals_mcp.contexts.networks import GetNetwork
from referrals_mcp.contexts.networks import NetworkMap
from referrals_mcp.contexts.networks import NetworkResult
from referrals_mcp.contexts.networks import NetworkSettings
from referrals_mcp.contexts.networks import read_network
from referrals_mcp.contexts.networks import read_network_map
from referrals_mcp.contexts.networks import ResearchNetwork
from referrals_mcp.contexts.reports import Report
from referrals_mcp.contexts.reports import ReportSettings
from referrals_mcp.contexts.reports import research_person
from referrals_mcp.contexts.space_chat import ChatGoneError
from referrals_mcp.contexts.space_chat import delete_chat
from referrals_mcp.contexts.space_chat import open_chat
from referrals_mcp.contexts.space_chat import Question
from referrals_mcp.contexts.space_chat import read_chat
from referrals_mcp.contexts.space_chat import send
from referrals_mcp.contexts.space_chat import SpaceAnswerError
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
# The request and up to two follow-ups, for an answer that lacks the JSON block it asks for.
_MAX_QUESTIONS = 3
# Statuses unique-api may answer while it restarts or is busy.
_PASSING_STATUSES = frozenset(
    {
        HTTPStatus.REQUEST_TIMEOUT,
        HTTPStatus.TOO_MANY_REQUESTS,
        *(status for status in HTTPStatus if status >= HTTPStatus.INTERNAL_SERVER_ERROR),
    }
)
_UNIQUE_FAILED = "Unique could not run the request. Try again later."

type JobKind = Literal["research_person", "research_network", "get_network", "research_lead"]
type JobResult = Report | NetworkResult
type OnProgress = Callable[[JobProgress], Awaitable[None]]
type JobStage = Literal["running", "done", "failed"]
_DOING: Final[dict[JobKind, str]] = {
    "research_person": "Researching the person",
    "research_network": "Researching the network",
    "get_network": "Reading the network",
    "research_lead": "Researching the lead",
}


class Jobs:
    """Runs requests in the spaces and reports where they stand, holding nothing between calls.

    A request takes minutes or hours, longer than a client waits for one tool call. Starting
    one opens a chat in its space and returns a job id, the job's sealed state (`Handles`).
    Asking after it reads that chat: the space keeps the run, so a restart of this server loses
    nothing. The chat is deleted once the job has its result or fails, unless `keep_chats` keeps
    it for local debugging. A job id whose chat is gone, because the job already ended or the
    chat was cleared, makes the request again.
    """

    def __init__(
        self,
        *,
        upstream: Upstream,
        settings: JobSettings,
        handles: Handles,
        reports: ReportSettings,
        network: NetworkSettings,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._upstream: Upstream = upstream
        self._settings: JobSettings = settings
        self._handles: Handles = handles
        self._reports: ReportSettings = reports
        self._network: NetworkSettings = network
        self._clock: Callable[[], float] = clock
        # The chats calls of this process are waiting on, each kept while a call waits on it.
        self._chats: weakref.WeakValueDictionary[str, _Chat] = weakref.WeakValueDictionary()

    async def start(
        self, request: JobRequest, *, to_end: bool, on_progress: OnProgress | None = None
    ) -> JobStatus:
        """Starts a job for `request` and waits for it a while, or with `to_end` until it ends,
        passing `on_progress` where it stands after each poll that leaves it running.

        `to_end` is for a caller that is itself a background task, which the client tracks and
        can cancel: cancelling it deletes the job's chat, which stops the space's run. A chat
        `keep_chats` keeps is not deleted, so its run goes on.
        """
        wait = self._new_wait(to_end=to_end, on_progress=on_progress)
        state = await self._open(request, restarted=False)
        return await self._follow(state, opened=True, wait=wait)

    async def get(self, job_id: str, *, on_progress: OnProgress | None = None) -> JobStatus:
        """Waits a while for the job, and returns where it stands."""
        state = self._handles.open(job_id)
        if state is None:
            raise UnknownJobError(
                "This is not a job id this server gave, or it is more than a day old. Make the "
                "request again."
            )
        return await self._follow(
            state, opened=False, wait=self._new_wait(to_end=False, on_progress=on_progress)
        )

    async def network_map(self, map_id: str) -> NetworkMap:
        """The network a finished job's `map_id` points to, read again for its map."""
        source = self._handles.open_map(map_id)
        if source is None:
            raise UnknownJobError(
                "This is not a map_id this server gave, or it is more than a day old. Call "
                "get_network for the person to get a new one."
            )
        network_map = await read_network_map(self._upstream, source)
        if network_map is None:
            raise JobFailedError("The network could not be read for its map. Try again later.")
        return network_map

    def _new_wait(self, *, to_end: bool, on_progress: OnProgress | None) -> _Wait:
        now = asyncio.get_running_loop().time()
        return _Wait(
            to_end=to_end,
            started=now,
            deadline=now + self._settings.wait_seconds,
            on_progress=on_progress,
        )

    async def _open(self, request: JobRequest, *, restarted: bool) -> JobState:
        try:
            chat_id = await open_chat(self._upstream, self._question(request))
        except UpstreamError:
            # Its message names Unique's URL and quotes the error body, which may echo the
            # request.
            _LOGGER.warning("Could not start a job", exc_info=True)
            raise JobFailedError(_UNIQUE_FAILED) from None
        span = trace.get_current_span()
        span.set_attribute("job.kind", request.kind)
        span.set_attribute("job.chat_id", chat_id)
        _LOGGER.info("Job started", extra={"chat_id": chat_id, "job_kind": request.kind})
        return JobState(
            request=request, chat_id=chat_id, started_at=self._clock(), restarted=restarted
        )

    async def _follow(self, state: JobState, *, opened: bool, wait: _Wait) -> JobStatus:
        """Waits for the job, following it to a new chat once when its chat is gone.

        A cancelled call deletes the chat it is waiting on when it opened that chat, since no
        caller holds its job id yet, and in `to_end` mode, where cancelling means stop.
        """
        moved = False
        # Every chat this call visits is held until it returns, so calls that wait on one chat
        # share what becomes of it: one call reads it at a time, and the others get the result
        # it took, its failure or the chat it moved to, even after this call has moved on.
        held: list[_Chat] = []
        try:
            while True:
                chat = self._chats.setdefault(state.chat_id, _Chat())
                held.append(chat)
                step = await self._wait(state, chat, moved=moved, wait=wait)
                if isinstance(step, JobStatus):
                    return step
                state, opened, moved = step.state, step.opened, True
        except JobFailedError as error:
            await _report(wait, state, str(error), stage="failed")
            raise
        except asyncio.CancelledError:
            if wait.to_end or opened:
                _LOGGER.warning("A job was cancelled", extra={"chat_id": state.chat_id})
                await self._delete_chat(state.chat_id, retry_after_seconds=0)
            raise

    async def _wait(
        self, state: JobState, chat: _Chat, *, moved: bool, wait: _Wait
    ) -> JobStatus | _Moved:
        while True:
            step = await self._step(state, chat, moved=moved)
            if isinstance(step, _Moved):
                return step
            progress = None
            if step is None:
                progress = self._progress(state, chat)
                await _report(wait, state, progress, stage="running")
            else:
                await _report(
                    wait, state, f"Done in {_took(self._clock() - state.started_at)}.", stage="done"
                )
            if step is not None or (
                not wait.to_end and asyncio.get_running_loop().time() >= wait.deadline
            ):
                return self._status(state, step, progress)
            await asyncio.sleep(self._settings.poll_interval_seconds)

    async def _step(
        self, state: JobState, chat: _Chat, *, moved: bool
    ) -> JobResult | _Moved | None:
        """Moves the job on once, or takes what another call made of it."""
        async with chat.lock:
            if chat.result is not None:
                return chat.result
            if chat.failure is not None:
                raise JobFailedError(chat.failure)
            if chat.moved_to is not None:
                return _Moved(state=chat.moved_to, opened=False)
            try:
                return await self._advance(state, chat)
            except ChatGoneError:
                if moved:
                    chat.failure = "The job's chat was deleted while it ran."
                    raise JobFailedError(chat.failure) from None
                _LOGGER.info("Job restarted", extra={"chat_id": state.chat_id})
                try:
                    chat.moved_to = await self._open(_again(state.request), restarted=True)
                except JobFailedError as error:
                    chat.failure = str(error)
                    raise
                return _Moved(state=chat.moved_to, opened=True)
            except JobFailedError:
                raise
            except SpaceAnswerError as error:
                # Its message may quote the space's answer, so it is not logged.
                _LOGGER.warning("The space gave no usable answer", extra={"chat_id": state.chat_id})
                await self._fail(state, chat, str(error))
            except UpstreamError as error:
                # Its message names Unique's URL and quotes the error body.
                _LOGGER.warning(
                    "A poll of a space chat failed", extra={"chat_id": state.chat_id}, exc_info=True
                )
                if not _passing(error):
                    await self._fail(state, chat, _UNIQUE_FAILED)
                await self._check_run_time(state, chat)
                return None
            except Exception:
                _LOGGER.exception("A job failed unexpectedly", extra={"chat_id": state.chat_id})
                await self._fail(state, chat, "The request failed unexpectedly.")

    async def _advance(self, state: JobState, chat: _Chat) -> JobResult | None:
        """Reads the chat once and moves the job on: the result once the answer is in the shape
        asked for, else a follow-up asking for that shape.
        """
        read = await read_chat(self._upstream, state.chat_id)
        chat.questions, chat.steps = read.questions, read.steps
        next_question = (
            None
            if read.answer is None or isinstance(state.request, ResearchPerson)
            else follow_up(read.answer.text)
        )
        if read.answer is not None and next_question is None:
            if isinstance(state.request, ResearchPerson):
                chat.result = Report.from_answer(read.answer)
            else:
                network, source = await read_network(
                    self._upstream, state.request, read.answer.text
                )
                chat.result = (
                    network
                    if source is None
                    else network.model_copy(update={"map_id": self._handles.seal(source)})
                )
            await self._delete_chat(
                state.chat_id, retry_after_seconds=self._settings.poll_interval_seconds
            )
            return chat.result
        await self._check_run_time(state, chat)
        if next_question is None:
            return None
        if read.questions >= _MAX_QUESTIONS:
            await self._fail(
                state, chat, "The space did not answer in the shape the request asks for."
            )
        try:
            await send(
                self._upstream,
                space_id=self._question(state.request).space_id,
                chat_id=state.chat_id,
                text=next_question,
            )
        except UpstreamError as error:
            if error.status_code == HTTPStatus.NOT_FOUND:
                # Raises ChatGoneError when the chat was deleted meanwhile.
                _ = await read_chat(self._upstream, state.chat_id)
            raise
        _LOGGER.info("Asked the space to finish its answer", extra={"chat_id": state.chat_id})
        return None

    async def _check_run_time(self, state: JobState, chat: _Chat) -> None:
        """Fails the job once it has run longer than its space may take."""
        if self._clock() - state.started_at > self._question(state.request).max_run_seconds:
            await self._fail(state, chat, "The space did not finish in time.")

    async def _fail(self, state: JobState, chat: _Chat, reason: str) -> NoReturn:
        chat.failure = reason
        await self._delete_chat(
            state.chat_id, retry_after_seconds=self._settings.poll_interval_seconds
        )
        raise JobFailedError(reason)

    async def _delete_chat(self, chat_id: str, *, retry_after_seconds: float) -> None:
        if self._settings.keep_chats:
            _LOGGER.info("Kept a space chat", extra={"chat_id": chat_id})
            return
        await delete_chat(self._upstream, chat_id=chat_id, retry_after_seconds=retry_after_seconds)

    def _question(self, request: JobRequest) -> Question:
        if isinstance(request, ResearchPerson):
            return research_person(self._reports, request.subject)
        return ask_network(self._network, request)

    def _progress(self, state: JobState, chat: _Chat) -> str:
        seconds = self._clock() - state.started_at
        doing = (
            _DOING[state.request.kind]
            if chat.questions <= 1
            else "Asking the space to finish its answer"
        )
        steps = {0: "no steps yet", 1: "1 step"}.get(chat.steps, f"{chat.steps} steps")
        return f"{doing}: {steps}, {_took(seconds)} so far."

    def _status(self, state: JobState, result: JobResult | None, progress: str | None) -> JobStatus:
        kind = state.request.kind
        network = result if isinstance(result, NetworkResult) else None
        if (
            isinstance(state.request, ResearchNetwork | GetNetwork)
            and network is not None
            and network.client is not None
        ):
            # A restart of this job asks for the client the space resolved, never the name again,
            # which the space might resolve to someone else.
            state = state.model_copy(
                update={"request": GetNetwork(client=network.client.client_id)}
            )
        return JobStatus(
            status="running" if result is None else "done",
            job_id=self._handles.seal(state),
            kind=kind,
            restarted=state.restarted,
            running_seconds=int(self._clock() - state.started_at),
            progress=progress,
            report=result if isinstance(result, Report) else None,
            network=network,
            next_step=_next_step(kind, result, network),
        )


def _took(seconds: float) -> str:
    return f"{int(seconds)} s" if seconds < 60 else f"{int(seconds // 60)} min"


async def _report(wait: _Wait, state: JobState, message: str, *, stage: JobStage) -> None:
    """Passes the progress on, best effort: a client that misses it still gets the result."""
    if wait.on_progress is None:
        return
    waited = asyncio.get_running_loop().time() - wait.started
    progress = JobProgress(
        request=state.request, stage=stage, waited_seconds=waited, message=message
    )
    try:
        await wait.on_progress(progress)
    except Exception:
        _LOGGER.warning(
            "Could not report a job's progress", extra={"chat_id": state.chat_id}, exc_info=True
        )


def _again(request: JobRequest) -> JobRequest:
    """The request to make again once its chat is gone. A network already researched is on
    file, so it is read rather than researched again.
    """
    if isinstance(request, ResearchNetwork):
        return GetNetwork(client=request.client)
    return request


def _passing(error: UpstreamError) -> bool:
    """Whether a request may succeed when tried again later, so the run is left alone: unique-api
    restarting or busy, or the connection failing. A response the client cannot read fails the
    job, as does any other error status.
    """
    if error.status_code is None:
        return not isinstance(error.__cause__, ValidationError)
    return error.status_code in _PASSING_STATUSES


class _Chat:
    """A chat calls of this process wait on, read by one at a time, and what became of it: the
    result, the failure, or the chat its job moved to.
    """

    def __init__(self) -> None:
        self.lock: asyncio.Lock = asyncio.Lock()
        self.result: JobResult | None = None
        self.failure: str | None = None
        self.moved_to: JobState | None = None
        # What the latest read of the chat found, for the progress of a job still running.
        self.questions: int = 0
        self.steps: int = 0


class _Wait(BaseModel):
    """How long a call waits for its job, and what it tells while it waits."""

    to_end: bool
    # The event loop's time when the call began, and when it stops waiting unless `to_end`.
    started: float
    deadline: float
    on_progress: OnProgress | None


class _Moved(BaseModel):
    """The job moved to a new chat, which `opened` says whether this call opened."""

    state: JobState
    opened: bool


def _next_step(kind: JobKind, result: JobResult | None, network: NetworkResult | None) -> str:
    if result is None:
        return (
            "The job is still running. Call get_job now with this job_id, and keep calling it "
            "until status is done. Do not stop, and do not ask the user whether to go on: they "
            "asked for the result, not for progress."
        )
    if network is None:
        return "Show the user the report text, keeping its numbered citations and sources."
    if network.status == "needs_choice":
        return (
            "The name fits more than one person. Show the user the candidates with what tells "
            "them apart, ask which one they mean, then make the same request with person set "
            'to {"type": "id", "client_id": ...}: the candidate\'s client_id when it has one, '
            "else its id."
        )
    if network.status == "not_found":
        return (
            "Nobody matching the name and place was found. Tell the user, and ask for a fuller "
            "name or a more precise place."
        )
    if kind == "research_lead":
        return "Show the user what the research found on the lead, with its sources."
    if network.leads_missing:
        return (
            "The research finished, but its leads could not be read. Show the user the "
            "narrative, then call get_network with the client's id to read the leads."
        )
    shown = (
        "Show the user the narrative, then the leads by rank with the reason for each. Keep the "
        "client's id: get_network reads this result again and research_lead takes it."
    )
    if network.status == "partial":
        shown = f"{shown} Say that the research stopped before it covered everyone."
    if network.map_id is not None:
        shown = (
            f"{shown} Then call show_network with map_id to show the network as a map. Never "
            "draw the network yourself."
        )
    return shown


class JobStatus(BaseModel):
    """Where a job stands. While it is running, call get_job with its job_id."""

    status: Literal["running", "done"] = Field(
        description="`running`: call get_job with job_id. `done`: see report or network."
    )
    job_id: str = Field(
        description="Pass it to get_job while the job is running. Once it is done, passing it "
        "makes the request again."
    )
    kind: JobKind = Field(description="The request the job runs.")
    restarted: bool = Field(
        description="True when the job had already ended or its run was lost, so its request "
        "was made again: a network is read from file, any other request runs again."
    )
    running_seconds: int = Field(description="Seconds the job has run, or took once it is done.")
    progress: str | None = Field(
        description="While the job runs, where it stands, such as the steps the research has "
        "taken, in words the user can be shown; null once it is done."
    )
    report: Report | None = Field(
        description="For research_person, once status is done; otherwise null."
    )
    network: NetworkResult | None = Field(
        description="For the network requests, once status is done; otherwise null."
    )
    next_step: str = Field(description="What to do with this result.")


class JobProgress(BaseModel):
    """Where a job stands, for a caller to pass on to its client while it waits: after each poll
    that leaves it running, and once when it is done or has failed.
    """

    request: JobRequest
    stage: JobStage
    waited_seconds: float = Field(
        description="Seconds the call has waited, which only grows, unlike the job's running "
        "time, which starts again when the job moves to a new chat."
    )
    message: str


class JobFailedError(Exception):
    """The job ran but gave no result. Its message says why, for the caller."""


class UnknownJobError(Exception):
    """The job id is not one this server sealed, or it has expired."""
