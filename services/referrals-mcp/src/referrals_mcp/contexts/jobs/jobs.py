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
from referrals_mcp.contexts.jobs.settings import JobSettings
from referrals_mcp.contexts.networks import ask_network
from referrals_mcp.contexts.networks import follow_up
from referrals_mcp.contexts.networks import GetNetwork
from referrals_mcp.contexts.networks import Lead
from referrals_mcp.contexts.networks import NetworkPeople
from referrals_mcp.contexts.networks import NetworkResult
from referrals_mcp.contexts.networks import NetworkSettings
from referrals_mcp.contexts.networks import NetworkSource
from referrals_mcp.contexts.networks import read_lead
from referrals_mcp.contexts.networks import read_network
from referrals_mcp.contexts.networks import read_people
from referrals_mcp.contexts.networks import ResearchLead
from referrals_mcp.contexts.networks import ResearchNetwork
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

type JobKind = Literal["research_network", "research_lead"]
type OnProgress = Callable[[JobProgress], Awaitable[None]]
type JobStage = Literal["running", "done", "failed"]
_DOING: Final[dict[str, str]] = {
    "research_network": "Researching the network",
    "get_network": "Reading the network",
    "research_lead": "Researching the lead",
}
_UNKNOWN_NETWORK = (
    "This is not a network_id this server gave, or it is more than a day old. Run "
    "research_network for the person again to get a new one."
)


class Jobs:
    """Runs requests in the network space and reports where they stand. A job's state is its id;
    in memory are only the limits' counts, the runs under way and each caller's starts.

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
        network: NetworkSettings,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._upstream: Upstream = upstream
        self._settings: JobSettings = settings
        self._handles: Handles = handles
        self._network: NetworkSettings = network
        self._clock: Callable[[], float] = clock
        # The chats calls of this process are waiting on, each kept while a call waits on it.
        self._chats: weakref.WeakValueDictionary[str, _Chat] = weakref.WeakValueDictionary()
        # The chats whose run may still go on, with when it must have ended, and the chats being
        # opened: what `max_running` counts.
        self._running: dict[str, float] = {}
        self._opening: int = 0
        # When each caller opened its chats in the last hour: what `starts_per_hour` counts.
        self._starts: dict[str, list[float]] = {}
        # The chats stopped at admission while their run went on past its time, with when: a poll
        # of one fails its job as out of time rather than making the request again.
        self._overrun: dict[str, float] = {}

    async def start(
        self,
        request: JobRequest,
        *,
        caller: str,
        to_end: bool,
        on_progress: OnProgress | None = None,
        on_admitted: Callable[[], None] | None = None,
    ) -> JobStatus:
        """Starts a job for `request` and waits for it a while, or with `to_end` until it ends,
        passing `on_progress` where it stands after each poll that leaves it running. `caller`
        names the sign-in whose hourly starts it counts against; `on_admitted` runs once the
        limits let the job start, before its chat opens.

        `to_end` is for a caller that is itself a background task, which the client tracks and
        can cancel: cancelling it deletes the job's chat, which stops the space's run. A chat
        `keep_chats` keeps is not deleted, so its run goes on.
        """
        wait = self._new_wait(caller=caller, to_end=to_end, on_progress=on_progress)
        state = await self._open(
            request, caller=caller, restarted=False, issued_at=None, on_admitted=on_admitted
        )
        return await self._follow(state, opened=True, wait=wait)

    async def get(
        self, job_id: str, *, caller: str, on_progress: OnProgress | None = None
    ) -> JobStatus:
        """Waits a while for the job and returns where it stands; a job whose chat is gone is made
        again, against `caller`'s hourly starts.
        """
        state = self._handles.open(job_id)
        if state is None:
            raise UnknownJobError(
                "This is not a job id this server gave, or it is more than a day old. Make the "
                "request again."
            )
        return await self._follow(
            state,
            opened=False,
            wait=self._new_wait(caller=caller, to_end=False, on_progress=on_progress),
        )

    def network(self, network_id: str, *, any_age: bool = False) -> NetworkSource:
        """The network a finished job's `network_id` points to, with `any_age` past its day too."""
        source = self._handles.open_network(network_id, any_age=any_age)
        if source is None:
            raise UnknownJobError(_UNKNOWN_NETWORK)
        return source

    async def network_people(self, network_id: str, *, offset: int, limit: int) -> NetworkPeople:
        """`limit` people from `offset` on of the network `network_id` points to, read from its
        result file.
        """
        people = await read_people(
            self._upstream, self.network(network_id), offset=offset, limit=limit
        )
        if people is None:
            raise JobFailedError("The network could not be read. Try again later.")
        return people

    async def lead_details(self, network_id: str, lead_id: str) -> Lead:
        """The lead `lead_id` of the network `network_id` points to, with their sources."""
        lead = await read_lead(self._upstream, self.network(network_id), lead_id)
        if lead is None:
            raise JobFailedError(
                "The lead could not be read: the network has no lead with this id, or it could "
                "not be read. Take the id from the network's leads, or try again later."
            )
        return lead

    def _new_wait(self, *, caller: str, to_end: bool, on_progress: OnProgress | None) -> _Wait:
        now = asyncio.get_running_loop().time()
        return _Wait(
            caller=caller,
            to_end=to_end,
            started=now,
            deadline=now + self._settings.wait_seconds,
            on_progress=on_progress,
        )

    async def _open(
        self,
        request: JobRequest,
        *,
        caller: str,
        restarted: bool,
        issued_at: float | None,
        on_admitted: Callable[[], None] | None = None,
    ) -> JobState:
        """Opens the job's chat for `caller`; `issued_at` is when its request was first made."""
        await self._admit(caller)
        if on_admitted is not None:
            on_admitted()
        started = self._clock()
        self._starts.setdefault(caller, []).append(started)
        self._opening += 1
        left_behind = False

        def keep_counted(chat_id: str) -> None:
            nonlocal left_behind
            left_behind = True
            _LOGGER.warning("Kept a job that failed to start counted", extra={"chat_id": chat_id})
            self._running[chat_id] = self._clock() + self._network.max_run_seconds

        try:
            chat_id = await open_chat(
                self._upstream,
                self._question(request),
                visible=self._settings.keep_chats,
                on_left=keep_counted,
            )
        except BaseException as error:
            # No chat left, as when it failed or the call was cancelled: nothing to count.
            if not left_behind and started in (counted := self._starts.get(caller, [])):
                counted.remove(started)
            if isinstance(error, UpstreamError):
                # Its message names Unique's URL and quotes the error body, which may echo the
                # request.
                _LOGGER.warning("Could not start a job", exc_info=True)
                raise JobFailedError(_UNIQUE_FAILED) from None
            raise
        finally:
            self._opening -= 1
        now = self._clock()
        self._running[chat_id] = now + self._network.max_run_seconds
        span = trace.get_current_span()
        span.set_attribute("job.kind", request.kind)
        span.set_attribute("job.chat_id", chat_id)
        _LOGGER.info("Job started", extra={"chat_id": chat_id, "job_kind": request.kind})
        return JobState(
            request=request,
            chat_id=chat_id,
            started_at=now,
            issued_at=now if issued_at is None else issued_at,
            restarted=restarted,
        )

    async def _admit(self, caller: str) -> None:
        """Refuses a job that `max_running` or `caller`'s hourly starts leave no room for."""
        await self._stop_overdue()
        self._claim_place()
        self._check_starts(caller)

    async def _stop_overdue(self) -> None:
        """Frees the places of overdue runs: one that ended keeps its chat for a poll, one still
        going is deleted; one not deleted keeps its place for one more run time.
        """
        now = self._clock()
        self._overrun = {
            chat: at for chat, at in self._overrun.items() if now < self._handles.expires_at(at)
        }
        for chat_id, until in list(self._running.items()):
            if until > now:
                continue
            if until + self._network.max_run_seconds <= now:
                _LOGGER.warning("Gave up stopping a job", extra={"chat_id": chat_id})
                _ = self._running.pop(chat_id, None)
                continue
            await self._stop_overdue_run(chat_id)

    async def _stop_overdue_run(self, chat_id: str) -> None:
        try:
            answer = (await read_chat(self._upstream, chat_id)).answer
            ended = answer is not None and follow_up(answer.text) is None
        except ChatGoneError, SpaceAnswerError:
            ended = True
        except Exception:
            # It may hold a finished answer, so it stays counted until it can be read.
            _LOGGER.warning(
                "Could not read an overdue job", extra={"chat_id": chat_id}, exc_info=True
            )
            return
        if ended:
            _ = self._running.pop(chat_id, None)
            return
        _LOGGER.info("Stopping a job nobody polled", extra={"chat_id": chat_id})
        self._overrun[chat_id] = self._clock()
        await self._delete_chat(chat_id, retry_after_seconds=0)

    def _claim_place(self) -> None:
        """Refuses a new run while `max_running` are under way."""
        if len(self._running) + self._opening >= self._settings.max_running:
            _LOGGER.warning(
                "Refused a job: too many running", extra={"running": len(self._running)}
            )
            raise TooManyJobsError(
                "This server already runs as many researches as it may at once "
                f"({self._settings.max_running}). Try again once one of them has finished."
            )

    def _check_starts(self, caller: str) -> None:
        """Refuses `caller` a start once it has `starts_per_hour` counted in the last hour."""
        now = self._clock()
        self._starts = {
            who: kept
            for who, at in self._starts.items()
            if (kept := [when for when in at if when > now - 3600])
        }
        starts = self._starts.setdefault(caller, [])
        if len(starts) >= self._settings.starts_per_hour:
            _LOGGER.warning("Refused a job: too many started in the last hour")
            raise TooManyJobsError(
                f"This sign-in has started {len(starts)} researches in the last hour, as many "
                "as it may. Try again later. Polling a job with get_job and show_progress is "
                "not limited, so the researches already running can still be followed."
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
        except TooManyJobsError:
            # Nothing ran, and the caller's newer run of the same request may be under way.
            raise
        except JobFailedError as error:
            await _report(wait, state, str(error), stage="failed", steps=0)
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
            step = await self._step(state, chat, moved=moved, caller=wait.caller)
            if isinstance(step, _Moved):
                return step
            if step is not None:
                status = self._status(state, step, None)
                await _report(
                    wait,
                    state,
                    f"Done in {_took(self._clock() - state.started_at)}.",
                    stage="done",
                    steps=chat.steps,
                    # Only a network to show: not a choice of people, nor nobody found.
                    network_id=status.network.network_id
                    if status.network and status.network.status in {"done", "partial"}
                    else None,
                )
                return status
            progress = self._progress(state, chat)
            await _report(wait, state, progress, stage="running", steps=chat.steps)
            if not wait.to_end and asyncio.get_running_loop().time() >= wait.deadline:
                return self._status(state, None, progress)
            await asyncio.sleep(self._settings.poll_interval_seconds)

    async def _step(
        self, state: JobState, chat: _Chat, *, moved: bool, caller: str
    ) -> _Result | _Moved | None:
        """Moves the job on once, or takes what another call made of it."""
        async with chat.lock:
            if chat.result is not None:
                return chat.result
            if chat.failure is not None:
                raise JobFailedError(chat.failure)
            if chat.moved_to is not None:
                return _Moved(state=chat.moved_to, opened=False)
            # A job this process did not open, as after a restart, holds its place too.
            _ = self._running.setdefault(
                state.chat_id, state.started_at + self._network.max_run_seconds
            )
            try:
                return await self._advance(state, chat)
            except ChatGoneError:
                _ = self._running.pop(state.chat_id, None)
                if moved:
                    chat.failure = "The job's chat was deleted while it ran."
                    raise JobFailedError(chat.failure) from None
                if state.chat_id in self._overrun:
                    chat.failure = "The space did not finish in time."
                    raise JobFailedError(chat.failure) from None
                left = self._handles.expires_at(state.issued_at) - self._clock()
                if left < self._network.max_run_seconds:
                    # Its new job id would expire before the run it starts could end.
                    raise UnknownJobError(
                        "This job's request was made too long ago to run it again. Make the "
                        "request again."
                    ) from None
                _LOGGER.info("Job restarted", extra={"chat_id": state.chat_id})
                try:
                    chat.moved_to = await self._open(
                        _again(state.request),
                        caller=caller,
                        restarted=True,
                        issued_at=state.issued_at,
                    )
                except TooManyJobsError:
                    # Refused before it ran: a later call may restart it.
                    raise
                except JobFailedError as error:
                    chat.failure = str(error)
                    raise
                return _Moved(state=chat.moved_to, opened=True)
            except JobFailedError:
                raise
            except SpaceAnswerError as error:
                # Its message may quote the space's answer, so it is not logged.
                _LOGGER.warning("The space gave no usable answer", extra={"chat_id": state.chat_id})
                await self._fail(state, chat, str(error), ended=True)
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

    async def _advance(self, state: JobState, chat: _Chat) -> _Result | None:
        """Reads the chat once and moves the job on: the result once the answer is in the shape
        asked for, else a follow-up asking for that shape.
        """
        read = await read_chat(self._upstream, state.chat_id)
        chat.questions, chat.steps = read.questions, read.steps
        next_question = None if read.answer is None else follow_up(read.answer.text)
        if read.answer is not None and next_question is None:
            network, source = read_network(
                state.request, read.answer.text, issued_at=state.issued_at
            )
            chat.result = _Result(network=network, source=source)
            await self._delete_chat(
                state.chat_id, retry_after_seconds=self._settings.poll_interval_seconds, ended=True
            )
            return chat.result
        await self._check_run_time(state, chat)
        if next_question is None:
            return None
        if read.questions >= _MAX_QUESTIONS:
            await self._fail(
                state,
                chat,
                "The space did not answer in the shape the request asks for.",
                ended=True,
            )
        try:
            await send(
                self._upstream,
                space_id=self._network.space_id,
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
        if self._clock() - state.started_at > self._network.max_run_seconds:
            await self._fail(state, chat, "The space did not finish in time.")

    async def _fail(
        self, state: JobState, chat: _Chat, reason: str, *, ended: bool = False
    ) -> NoReturn:
        chat.failure = reason
        await self._delete_chat(
            state.chat_id, retry_after_seconds=self._settings.poll_interval_seconds, ended=ended
        )
        raise JobFailedError(reason)

    async def _delete_chat(
        self, chat_id: str, *, retry_after_seconds: float, ended: bool = False
    ) -> None:
        """Deletes the chat to stop its run, which keeps its place until `ended` or deleted."""
        if self._settings.keep_chats:
            _ = self._running.pop(chat_id, None)
            _LOGGER.info("Kept a space chat", extra={"chat_id": chat_id})
            return
        if ended:
            _ = self._running.pop(chat_id, None)
        if await delete_chat(
            self._upstream, chat_id=chat_id, retry_after_seconds=retry_after_seconds
        ):
            _ = self._running.pop(chat_id, None)

    def _question(self, request: JobRequest) -> Question:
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

    def _status(self, state: JobState, result: _Result | None, progress: str | None) -> JobStatus:
        kind: JobKind = (
            "research_lead" if isinstance(state.request, ResearchLead) else "research_network"
        )
        network = None
        if result is not None:
            network_id = None if result.source is None else self._handles.seal(result.source)
            if network_id is not None and self._handles.open_network(network_id) is None:
                # A lead's research may end after its network's day, when its id opens nothing.
                network_id = None
            network = result.network.model_copy(update={"network_id": network_id})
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
            status="running" if network is None else "done",
            job_id=self._handles.seal(state),
            kind=kind,
            restarted=state.restarted,
            running_seconds=int(self._clock() - state.started_at),
            progress=progress,
            network=network,
            next_step=_next_step(kind, network),
        )


def _took(seconds: float) -> str:
    return f"{int(seconds)} s" if seconds < 60 else f"{int(seconds // 60)} min"


async def _report(
    wait: _Wait,
    state: JobState,
    message: str,
    *,
    stage: JobStage,
    steps: int,
    network_id: str | None = None,
) -> None:
    """Passes the progress on, best effort: a client that misses it still gets the result."""
    if wait.on_progress is None:
        return
    waited = asyncio.get_running_loop().time() - wait.started
    progress = JobProgress(
        request=state.request,
        stage=stage,
        waited_seconds=waited,
        message=message,
        steps=steps,
        network_id=network_id,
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
        self.result: _Result | None = None
        self.failure: str | None = None
        self.moved_to: JobState | None = None
        # What the latest read of the chat found, for the progress of a job still running.
        self.questions: int = 0
        self.steps: int = 0


class _Wait(BaseModel):
    """How long a call waits for its job, and what it tells while it waits."""

    # The sign-in a chat this call opens counts against.
    caller: str
    to_end: bool
    # The event loop's time when the call began, and when it stops waiting unless `to_end`.
    started: float
    deadline: float
    on_progress: OnProgress | None


class _Moved(BaseModel):
    """The job moved to a new chat, which `opened` says whether this call opened."""

    state: JobState
    opened: bool


class _Result(BaseModel):
    """A finished job's answer, and the result file of the network it is about, if any."""

    network: NetworkResult
    source: NetworkSource | None


def _next_step(kind: JobKind, network: NetworkResult | None) -> str:
    if network is None:
        return (
            "The job is still running. If you have not called show_progress for this research "
            f"yet, call it once now with tool `{kind}` and the arguments you called {kind} "
            "with, so the user sees it run. Then call get_job with this job_id, and keep calling "
            "it until status is done. Do not stop, and do not ask the user whether to go on: "
            "they asked for the result, not for progress."
        )
    if network.status == "needs_choice" and kind == "research_lead":
        return (
            "The lead fits more than one person of the network. Show the user the candidates "
            "with what tells them apart, ask which one they mean, then call research_lead again "
            "with the same network_id and lead set to the candidate's id."
        )
    if network.status == "not_found" and kind == "research_lead":
        return (
            "The network has no such lead. Tell the user, ask which person of the network they "
            "mean, then call research_lead again with the same network_id and that lead."
        )
    if network.status == "needs_choice":
        return (
            "The name fits more than one person. Show the user the candidates with what tells "
            "them apart, ask which one they mean, then call research_network again with person "
            'set to {"type": "id", "client_id": ...}: the candidate\'s client_id when it has one, '
            "else its id."
        )
    if network.status == "not_found":
        return (
            "Nobody matching the name and place was found. Tell the user, and ask for a fuller "
            "name or a more precise place."
        )
    told = (
        "Tell the user what the research found on the lead, from the narrative and the lead's "
        "sources."
        if kind == "research_lead"
        else "Tell the user what the research found: the narrative, in your own words, with "
        "the leads by rank and the reason for each."
    )
    if network.status == "partial":
        told = f"{told} Say that the research stopped before it covered everyone."
    if network.network_id is None:
        return f"{told} The network is not on file, so there is no map to show."
    shown = (
        "show_network with network_id and lead_id set to the lead's id"
        if kind == "research_lead"
        else "show_network with network_id"
    )
    return (
        f"First write your answer: {told} Write all of it before you call any tool. Then, as "
        f"the last thing in your reply, call {shown}: it shows the user the network as a map "
        "under your answer. After it, add at most one short line. Never draw the network "
        "yourself. get_network_people gives the network's people, best first, and "
        "get_lead_details one lead with their sources."
    )


class JobStatus(BaseModel):
    """Where a job stands. While it is running, call get_job with its job_id."""

    status: Literal["running", "done"] = Field(
        description="`running`: call get_job with job_id. `done`: see network."
    )
    job_id: str = Field(
        description="Pass it to get_job while the job is running. Once it is done, passing it "
        "makes the request again."
    )
    kind: JobKind = Field(description="The research the job runs.")
    restarted: bool = Field(
        description="True when the job had already ended or its run was lost, so its request "
        "was made again: a network is read from file, a lead's research runs again."
    )
    running_seconds: int = Field(description="Seconds the job has run, or took once it is done.")
    progress: str | None = Field(
        description="While the job runs, where it stands, such as the steps the research has "
        "taken, in words the user can be shown; null once it is done."
    )
    network: NetworkResult | None = Field(description="Once status is done; otherwise null.")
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
    steps: int = Field(description="The steps the space has taken in the job's chat so far.")
    network_id: str | None = Field(
        default=None, description="Once it is done, the id of the network it is about, if any."
    )


class JobFailedError(Exception):
    """The job ran but gave no result. Its message says why, for the caller."""


class TooManyJobsError(JobFailedError):
    """`max_running` jobs are under way, or the caller started `starts_per_hour` this hour."""


class UnknownJobError(Exception):
    """The job id is not one this server sealed, or it has expired."""
