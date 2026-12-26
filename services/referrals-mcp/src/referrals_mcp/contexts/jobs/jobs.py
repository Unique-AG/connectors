import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from datetime import UTC
from http import HTTPStatus
import logging
import time
from typing import ClassVar, Final, Literal, NoReturn
import uuid
import weakref

from opentelemetry import trace
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import ValidationError

from referrals_mcp.contexts.credits import CreditsLeft
from referrals_mcp.contexts.jobs.handles import Handles
from referrals_mcp.contexts.jobs.handles import JobRequest
from referrals_mcp.contexts.jobs.handles import JobState
from referrals_mcp.contexts.jobs.settings import JobSettings
from referrals_mcp.contexts.networks import ask_network
from referrals_mcp.contexts.networks import follow_up
from referrals_mcp.contexts.networks import GetNetwork
from referrals_mcp.contexts.networks import Lead
from referrals_mcp.contexts.networks import NetworkPeople
from referrals_mcp.contexts.networks import NetworkReplacedError
from referrals_mcp.contexts.networks import NetworkResult
from referrals_mcp.contexts.networks import NetworkSettings
from referrals_mcp.contexts.networks import NetworkSource
from referrals_mcp.contexts.networks import pin_drawing
from referrals_mcp.contexts.networks import read_lead
from referrals_mcp.contexts.networks import read_network
from referrals_mcp.contexts.networks import read_people
from referrals_mcp.contexts.networks import read_records
from referrals_mcp.contexts.networks import ResearchLead
from referrals_mcp.contexts.networks import ResearchNetwork
from referrals_mcp.contexts.networks import ResearchRecords
from referrals_mcp.contexts.space_chat import ChatGoneError
from referrals_mcp.contexts.space_chat import create_chat
from referrals_mcp.contexts.space_chat import delete_chat
from referrals_mcp.contexts.space_chat import Question
from referrals_mcp.contexts.space_chat import read_chat
from referrals_mcp.contexts.space_chat import send
from referrals_mcp.contexts.space_chat import SpaceAnswerError
from referrals_mcp.persistence import JobRecord
from referrals_mcp.persistence import JobStore
from referrals_mcp.persistence import LeaseRefusal
from referrals_mcp.upstream import UpstreamError
from referrals_mcp.upstream import Upstreams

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
_START_TOO_SLOW = "Starting the request took too long, so it was stopped. Try again."
_TIMED_OUT = "The space did not finish in time."
_QUIET_START_SECONDS = 300

type JobKind = Literal["research_network", "research_lead"]
type OnProgress = Callable[[JobProgress], Awaitable[None]]
type JobStage = Literal["running", "done", "failed"]
# What the sweep found the chat of a job holding its lease to be: still running, not read this
# time, its run over so the lease ended, or gone or abandoned so the job was forgotten.
type _LeaseCheck = Literal["running", "unread", "ended", "forgotten"]
_DOING: Final[dict[str, str]] = {
    "research_network": "Researching the network",
    "get_network": "Reading the network",
    "research_lead": "Researching the lead",
}
# What a lead's job keeps when its first seal found no drawing to seal its network to.
_NO_DRAWING = ""
_UNKNOWN_JOB = "This is not a job id this server gave, or it has expired. Make the request again."
_REPLACED_NETWORK = (
    "A later research of this person drew this network again, so this network_id no longer "
    "opens it. Use the network_id of the latest research."
)
_UNKNOWN_NETWORK = (
    "This is not a network_id this server gave, or it has expired. Run research_network for "
    "the person again to get a new one."
)
_UNKNOWN_PERSON = (
    "No research of yours gave this id. Run research_network for the person by name and place, "
    "and use an id its result gives."
)


class Jobs:
    """Runs requests in the network space and reports where they stand. A job's state is its id;
    each job's lease and chat record are in Postgres, and in memory only the runs under way.

    A request takes minutes or hours, longer than a client waits for one tool call. Starting
    one reserves a lease of a pool user, opens a chat in its space as that user and returns a
    job id, the job's sealed state (`Handles`). Asking after it reads that chat: the space keeps
    the run, so a restart of this server loses nothing. Once the run has its answer the lease
    ends, while the chat record keeps the chat and its answer for every later call until the job
    id expires, at the end of the business days results are kept for, when the sweep deletes it.
    A job that fails or is cancelled has its chat deleted at once. `keep_chats` keeps every chat
    for local debugging. A job id whose chat is gone, because the chat was cleared, makes the
    request again.
    """

    def __init__(
        self,
        *,
        upstreams: Upstreams,
        client_caps: Mapping[str, int],
        store: JobStore,
        settings: JobSettings,
        handles: Handles,
        network: NetworkSettings,
        self_registered_cap: int = 0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._upstreams: Upstreams = upstreams
        self._client_caps: Mapping[str, int] = client_caps
        # The cap of a client that is not in `client_caps`, as one that signed itself up.
        self._self_registered_cap: int = self_registered_cap
        self._store: JobStore = store
        self._settings: JobSettings = settings
        self._handles: Handles = handles
        self._network: NetworkSettings = network
        self._clock: Callable[[], float] = clock
        # The chats calls of this process are waiting on, each kept while a call waits on it.
        self._chats: weakref.WeakValueDictionary[str, _Chat] = weakref.WeakValueDictionary()
        # The chats the sweep stopped while their run went on past its time, with when: a poll
        # of one fails its job as out of time rather than making the request again.
        self._overrun: dict[str, float] = {}

    def client(self, client_id: str | None) -> ClientScope:
        """The OAuth client `client_id` as the jobs know it: by an opaque key, with its cap. None
        is the one caller of a server without sign-in, held to the server's cap alone.
        """
        if client_id is None:
            return ClientScope(key=self._handles.client_key(""), max_running_jobs=None)
        return ClientScope(
            key=self._handles.client_key(client_id),
            max_running_jobs=self._client_caps.get(client_id, self._self_registered_cap),
        )

    async def start(
        self,
        request: JobRequest,
        *,
        client: ClientScope,
        to_end: bool,
        on_progress: OnProgress | None = None,
        on_admitted: Callable[[str], None] | None = None,
    ) -> JobStatus:
        """Starts a job for `request` and waits for it a while, or with `to_end` until it ends,
        passing `on_progress` where it stands after each poll that leaves it running. `client`
        is the OAuth client the job runs for and counts against; `on_admitted` runs once the
        caps let the job start, before its chat opens, with the id its progress goes by.

        `to_end` is for a caller that is itself a background task, which the client tracks and
        can cancel: cancelling it deletes the job's chat, which stops the space's run. A chat
        `keep_chats` keeps is not deleted, so its run goes on.
        """
        wait = self._new_wait(client=client, to_end=to_end, on_progress=on_progress)
        state = await self._open(
            request,
            client=client,
            restarted=False,
            issued_at=None,
            progress_id=uuid.uuid4().hex,
            on_admitted=on_admitted,
        )
        return await self._follow(state, opened=True, wait=wait)

    async def get(
        self, job_id: str, *, client: ClientScope, on_progress: OnProgress | None = None
    ) -> JobStatus:
        """Waits a while for the job and returns where it stands; a job whose chat is gone is made
        again, against `client`'s caps. A job of another client is as unknown as a forged id.
        """
        state = self._handles.open(job_id, client_key=client.key)
        if state is None:
            raise UnknownJobError(_UNKNOWN_JOB)
        return await self._follow(
            state,
            opened=False,
            wait=self._new_wait(client=client, to_end=False, on_progress=on_progress),
        )

    def network(
        self, network_id: str, *, client: ClientScope, any_age: bool = False
    ) -> NetworkSource:
        """The network a finished job of `client` points to with `network_id`, with `any_age`
        past its expiry too.
        """
        source = self._handles.open_network(network_id, client_key=client.key, any_age=any_age)
        if source is None:
            raise UnknownJobError(_UNKNOWN_NETWORK)
        return source

    def progress_id_of(self, job_id: str, *, client: ClientScope) -> str:
        """The progress id of `client`'s job `job_id`, which every id the job is given shares."""
        state = self._handles.open(job_id, client_key=client.key)
        if state is None:
            raise UnknownJobError(_UNKNOWN_JOB)
        return state.progress_id

    def kind_of(self, job_id: str, *, client: ClientScope) -> JobKind:
        """The research `client`'s job `job_id` runs."""
        state = self._handles.open(job_id, client_key=client.key)
        if state is None:
            raise UnknownJobError(_UNKNOWN_JOB)
        return _kind(state.request)

    async def network_people(
        self, network_id: str, *, client: ClientScope, offset: int, limit: int
    ) -> NetworkPeople:
        """`limit` people from `offset` on of the network `network_id` points to, read from its
        result file as the pool user the network was found as.
        """
        source = self.network(network_id, client=client)
        try:
            people = await read_people(
                self._upstreams.of(source.user_id), source, offset=offset, limit=limit
            )
        except NetworkReplacedError:
            raise JobFailedError(_REPLACED_NETWORK) from None
        if people is None:
            raise JobFailedError("The network could not be read. Try again later.")
        return people

    async def research_records(
        self, network_id: str, *, client: ClientScope, offset: int, limit: int
    ) -> ResearchRecords:
        """`limit` research records from `offset` on of the network `network_id` points to, read
        from its result file as the pool user the network was found as.
        """
        source = self.network(network_id, client=client)
        try:
            records = await read_records(
                self._upstreams.of(source.user_id), source, offset=offset, limit=limit
            )
        except NetworkReplacedError:
            raise JobFailedError(_REPLACED_NETWORK) from None
        if records is None:
            raise JobFailedError(
                "The research records could not be read: the network was researched before the "
                "space kept them, or its file could not be read. Try again later."
            )
        return records

    async def lead_details(self, network_id: str, lead_id: str, *, client: ClientScope) -> Lead:
        """The lead `lead_id` of the network `network_id` points to, with their sources."""
        source = self.network(network_id, client=client)
        try:
            lead = await read_lead(self._upstreams.of(source.user_id), source, lead_id)
        except NetworkReplacedError:
            raise JobFailedError(_REPLACED_NETWORK) from None
        if lead is None:
            raise JobFailedError(
                "The lead could not be read: the network has no lead with this id, or it could "
                "not be read. Take the id from the network's leads, or try again later."
            )
        return lead

    async def sweep(self) -> None:
        """Deletes, as its pool user, every recorded chat whose time to delete it has come, and
        forgets the job. A chat that could not be deleted stays on record for the next sweep.
        Never every chat of a user at once: that would stop the jobs still running.

        Forgets the jobs that reserved a lease and never recorded a chat, once quiet longer than
        opening one takes. Then reads the chat of every job holding its lease, and ends the lease
        of a run that is over, while the chat keeps the answer. A run still going after the
        longest a run may take is timed out: its lease ends and its chat is due for deletion in
        one step, so a call that reads its answer later fails it, and the chat is deleted and the
        job forgotten. A chat that cannot be deleted stays due for the next sweep. A chat that
        cannot be read only has its lease ended, and stays until its results expire, since its
        run may have ended with an answer.
        """
        now = self._clock()
        cutoff = now - self._network.max_run_seconds
        self._overrun = {
            chat: at for chat, at in self._overrun.items() if now < self._handles.expires_at(at)
        }
        for job in await self._store.chats_due(now):
            assert job.chat_id is not None, "a chat due for deletion is recorded"
            if await self._stop(job.user_id, job.chat_id, retry_after_seconds=0):
                await self._store.forget(job.id)
        # A job that stopped before it opened its chat, as when its server did.
        await self._store.forget_chatless(now - self._quiet_seconds)
        for job in await self._store.leases_started_before(cutoff):
            if job.chat_id is None:
                continue
            if job.lease_ended:
                continue
            check = await self._end_if_ended(job, now=now)
            if check in {"ended", "forgotten"}:
                continue
            # No lease outlives the sweep after the longest a run may take.
            if check == "unread":
                # The run may have ended with an answer, so its chat stays until results expire.
                if await self._store.end_lease(job.chat_id, at=now):
                    _LOGGER.warning(
                        "Ended the lease of a job past its run time whose chat could not be read",
                        extra={"chat_id": job.chat_id},
                    )
                continue
            # A call that read the run's answer meanwhile ended the lease, and keeps the chat.
            if not await self._store.time_out(job.chat_id, at=now):
                continue
            _LOGGER.info("Stopping a job past its run time", extra={"chat_id": job.chat_id})
            self._overrun[job.chat_id] = now
            if await self._stop(job.user_id, job.chat_id, retry_after_seconds=0):
                await self._store.forget(job.id)
                continue
            _LOGGER.warning(
                "Timed out a job past its run time; its chat is left for the sweep",
                extra={"chat_id": job.chat_id},
            )
        for job in await self._store.leases_running_since(cutoff):
            _ = await self._end_if_ended(job, now=now)

    async def sweep_periodically(self) -> None:
        """Sweeps now and once per `sweep_interval_seconds` after, until cancelled. A failed sweep
        is logged, and the next one tries again.
        """
        while True:
            try:
                await self.sweep()
            except Exception:
                _LOGGER.warning("Could not sweep the jobs", exc_info=True)
            await asyncio.sleep(self._settings.sweep_interval_seconds)

    async def _end_if_ended(self, job: JobRecord, *, now: float) -> _LeaseCheck:
        """Ends the lease once its chat's run is over: its answer is final, or the space stopped.
        An answer the job's next call would ask the space to finish keeps the lease, so a place is
        never handed out twice. Forgets a job whose chat is gone.
        """
        assert job.chat_id is not None, "a job holding its lease here has recorded its chat"
        try:
            read = await read_chat(self._upstreams.of(job.user_id), job.chat_id)
        except ChatGoneError:
            await self._store.forget(job.id)
            return "forgotten"
        except SpaceAnswerError:
            # The space stopped its turn; its job fails on its next call.
            pass
        except UpstreamError:
            # Its message names Unique's URL and quotes the error body.
            _LOGGER.warning(
                "Could not read the chat of a running job",
                extra={"chat_id": job.chat_id},
                exc_info=True,
            )
            return "unread"
        else:
            if read.questions == 0:
                return "forgotten" if await self._forget_if_abandoned(job, now=now) else "running"
            if read.answer is None or (
                _asks_more(read.answer.text) and read.questions < _MAX_QUESTIONS
            ):
                return "running"
        await self._store.end_lease(job.chat_id, at=now)
        _LOGGER.info("Freed the place of an ended run", extra={"chat_id": job.chat_id})
        return "ended"

    async def _forget_if_abandoned(self, job: JobRecord, *, now: float) -> bool:
        """Deletes a chat that was never asked anything, and forgets its job, once it has been
        quiet since it was recorded longer than asking takes: its server stopped between
        recording it and asking. Returns whether it did.
        """
        assert job.chat_id is not None, "a job holding its lease here has recorded its chat"
        assert job.chat_at is not None, "a chat is recorded with when"
        if now - job.chat_at <= self._quiet_seconds:
            return False
        if not await self._stop(job.user_id, job.chat_id, retry_after_seconds=0):
            return False
        await self._store.forget(job.id)
        _LOGGER.info("Deleted a chat never asked anything", extra={"chat_id": job.chat_id})
        return True

    @property
    def _quiet_seconds(self) -> float:
        """How long a job may go from reserving its lease to recording its chat, or from that to
        asking the question, before the sweep takes it for abandoned: 5 minutes, or longer when one
        call to Unique may take longer with its retries.
        """
        return max(_QUIET_START_SECONDS, self._upstreams.longest_call_seconds)

    def _new_wait(
        self, *, client: ClientScope, to_end: bool, on_progress: OnProgress | None
    ) -> _Wait:
        now = asyncio.get_running_loop().time()
        return _Wait(
            client=client,
            to_end=to_end,
            started=now,
            deadline=now + self._settings.wait_seconds,
            on_progress=on_progress,
        )

    async def _open(
        self,
        request: JobRequest,
        *,
        client: ClientScope,
        restarted: bool,
        issued_at: float | None,
        progress_id: str,
        on_admitted: Callable[[str], None] | None = None,
        user_id: str | None = None,
    ) -> JobState:
        """Opens the job's chat for `client` as the pool user it leases; `issued_at` is when its
        request was first made. A job leases `user_id` when given, else the user whose files keep
        the person the request names by id, else the pool user with the fewest leases.
        """
        bound_to = user_id if user_id is not None else await self._home_of(request, client)
        job = await self._reserve_lease(client, bound_to=bound_to)
        if on_admitted is not None:
            try:
                on_admitted(progress_id)
            except BaseException:
                await self._unwind_start(job.id, left_chat=None)
                raise
        upstream = self._upstreams.of(job.user_id)
        question = self._question(request)
        try:
            chat_id = await create_chat(upstream, question, visible=self._settings.keep_chats)
        except BaseException as error:
            await self._unwind_start(job.id, left_chat=None)
            if isinstance(error, UpstreamError):
                raise _start_failed() from None
            raise
        try:
            # On record before the question starts a run: a server that stops in between leaves
            # an empty chat the sweep deletes.
            now = self._clock()
            # One reading for the chat's deletion and the job id's expiry, so midnight cannot
            # fall between them.
            issued = now if issued_at is None else issued_at
            attached = await self._store.record_chat(
                job.id, chat_id, at=now, delete_after=self._handles.expires_at(issued)
            )
            if attached:
                await send(
                    upstream, space_id=question.space_id, chat_id=chat_id, text=question.text
                )
        except BaseException as error:
            # Cancelled or failed before the job has an id to follow it by: stop its run.
            stopped = await self._stop(job.user_id, chat_id, retry_after_seconds=0)
            if not stopped:
                _LOGGER.warning(
                    "Kept the lease of a job that failed to start", extra={"chat_id": chat_id}
                )
            await self._unwind_start(job.id, left_chat=None if stopped else chat_id)
            if isinstance(error, UpstreamError):
                raise _start_failed() from None
            raise
        if not attached:
            # The sweep took the job for abandoned, so it has no lease to run under.
            if not await self._stop(job.user_id, chat_id, retry_after_seconds=0):
                _LOGGER.warning(
                    "Could not delete the chat of a job the sweep forgot",
                    extra={"chat_id": chat_id},
                )
            raise JobFailedError(_START_TOO_SLOW)
        span = trace.get_current_span()
        span.set_attribute("job.kind", request.kind)
        span.set_attribute("job.chat_id", chat_id)
        _LOGGER.info("Job started", extra={"chat_id": chat_id, "job_kind": request.kind})
        return JobState(
            request=request,
            chat_id=chat_id,
            user_id=job.user_id,
            client_key=client.key,
            started_at=self._clock(),
            issued_at=issued,
            restarted=restarted,
            progress_id=progress_id,
        )

    async def _home_of(self, request: JobRequest, client: ClientScope) -> str | None:
        """The pool user whose files keep the person `request` is about, since the space finds
        a person by id only there: a lead's network names it, and an id an answer gave `client`
        was recorded with it. None for a person named by name and place, whom any user may
        research. An id no answer gave `client` is refused.
        """
        if isinstance(request, ResearchLead):
            return request.network.user_id
        if not isinstance(request.client, str):
            return None
        user_id = await self._store.person_user(client.key, request.client)
        if user_id is None:
            raise JobFailedError(_UNKNOWN_PERSON)
        return user_id

    async def _reserve_lease(self, client: ClientScope, *, bound_to: str | None) -> JobRecord:
        """Reserves a lease of the pool user with the fewest leases, or of `bound_to` alone, or
        refuses a job that the client's cap, the server's or that user's leaves no room for.
        """
        taken = await self._store.reserve_lease(
            users=self._upstreams.pool,
            per_user=self._settings.max_jobs_per_user,
            client_key=client.key,
            client_cap=client.max_running_jobs,
            now=self._clock(),
            bound_to=bound_to,
        )
        if isinstance(taken, JobRecord):
            return taken
        _LOGGER.warning("Refused a job: too many running", extra={"cap": taken.cap})
        limit = (
            client.max_running_jobs
            if taken.cap == "client" and client.max_running_jobs is not None
            else self._settings.max_jobs_per_user
            if taken.cap == "user"
            else self._settings.max_running_jobs(len(self._upstreams.pool))
        )
        raise TooManyJobsError(_refusal(taken, limit=limit))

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
                await self._delete_chat(state, retry_after_seconds=0)
            raise

    async def _wait(
        self, state: JobState, chat: _Chat, *, moved: bool, wait: _Wait
    ) -> JobStatus | _Moved:
        while True:
            step = await self._step(state, chat, moved=moved, client=wait.client)
            if isinstance(step, _Moved):
                return step
            if step is not None:
                status = self._status(state, step, None)
                await _report(
                    wait,
                    state,
                    f"Done in {_took(step.took_seconds)}.",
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
        self, state: JobState, chat: _Chat, *, moved: bool, client: ClientScope
    ) -> _Result | _Moved | None:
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
                await self._update_job(state.chat_id, self._store.forget_by_chat(state.chat_id))
                if moved:
                    chat.failure = "The job's chat was deleted while it ran."
                    raise JobFailedError(chat.failure) from None
                if state.chat_id in self._overrun:
                    chat.failure = _TIMED_OUT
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
                        client=client,
                        restarted=True,
                        issued_at=state.issued_at,
                        progress_id=state.progress_id,
                        # The space keeps what the run found in this user's files.
                        user_id=state.user_id,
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

    async def _advance(self, state: JobState, chat: _Chat) -> _Result | None:
        """Reads the chat once and moves the job on: the result once the answer is in the shape
        asked for, else a follow-up asking for that shape.
        """
        upstream = self._upstreams.of(state.user_id)
        read = await read_chat(upstream, state.chat_id)
        chat.questions, chat.steps = read.questions, read.steps
        next_question = None if read.answer is None else follow_up(read.answer.text)
        if read.answer is not None and next_question is None:
            finished = read.answer.completed_at
            network, source = read_network(
                state.request,
                read.answer.text,
                issued_at=state.issued_at,
                user_id=state.user_id,
                client_key=state.client_key,
            )
            recorded = await self._record_people(state, network)
            if not recorded and not self._past_run_time(state):
                return None
            if await self._timed_out(state.chat_id):
                await self._fail(state, chat, _TIMED_OUT)
            if source is not None and isinstance(state.request, ResearchLead):
                source = await self._pin(
                    state,
                    source,
                    # Without its time, the latest the answer can come, the same each time it is
                    # read.
                    drawn_by=state.started_at + self._network.max_run_seconds
                    if finished is None
                    else finished,
                )
            chat.result = _Result(
                network=network,
                source=source,
                took_seconds=int(
                    max(0, (self._clock() if finished is None else finished) - state.started_at)
                ),
                people_recorded=recorded,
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
                upstream,
                space_id=self._network.space_id,
                chat_id=state.chat_id,
                text=next_question,
            )
        except UpstreamError as error:
            if error.status_code == HTTPStatus.NOT_FOUND:
                # Raises ChatGoneError when the chat was deleted meanwhile.
                _ = await read_chat(upstream, state.chat_id)
            raise
        _LOGGER.info("Asked the space to finish its answer", extra={"chat_id": state.chat_id})
        return None

    async def _record_people(self, state: JobState, network: NetworkResult) -> bool:
        """Records the person ids `network` gives with the job's pool user, and returns whether it
        could. An id not on record is refused in every later request, so a job whose ids could not
        be recorded keeps running, and its next poll reads the answer and records them again,
        until its run time is up: then it answers without them rather than lose the answer.
        """
        if isinstance(state.request, ResearchLead):
            return True
        try:
            await self._store.record_people(
                state.client_key, _person_ids(network), user_id=state.user_id, at=self._clock()
            )
        except Exception:
            _LOGGER.warning(
                "Could not record the person ids of an answer",
                extra={"chat_id": state.chat_id},
                exc_info=True,
            )
            return False
        return True

    async def _check_run_time(self, state: JobState, chat: _Chat) -> None:
        """Fails the job once it has run longer than its space may take."""
        if self._past_run_time(state):
            await self._fail(state, chat, _TIMED_OUT)

    def _past_run_time(self, state: JobState) -> bool:
        return self._clock() - state.started_at > self._network.max_run_seconds

    async def _fail(self, state: JobState, chat: _Chat, reason: str) -> NoReturn:
        chat.failure = reason
        await self._delete_chat(state, retry_after_seconds=self._settings.poll_interval_seconds)
        raise JobFailedError(reason)

    async def _delete_chat(self, state: JobState, *, retry_after_seconds: float) -> None:
        """Deletes the chat to stop its run, and forgets the job once the chat is gone. While the
        chat is not deleted the job keeps its lease, and the sweep deletes the chat from now on.
        """
        if await self._stop(state.user_id, state.chat_id, retry_after_seconds=retry_after_seconds):
            await self._update_job(state.chat_id, self._store.forget_by_chat(state.chat_id))
        else:
            await self._update_job(
                state.chat_id, self._store.delete_chat_soon(state.chat_id, at=self._clock())
            )

    async def _stop(self, user_id: str, chat_id: str, *, retry_after_seconds: float) -> bool:
        """Deletes the chat as `user_id` to stop its run, unless `keep_chats` keeps it. Whether
        it is gone or kept, so its job may be forgotten.
        """
        if self._settings.keep_chats:
            _LOGGER.info("Kept a space chat", extra={"chat_id": chat_id})
            return True
        return await delete_chat(
            self._upstreams.of(user_id), chat_id=chat_id, retry_after_seconds=retry_after_seconds
        )

    async def _unwind_start(self, job_id: str, *, left_chat: str | None) -> None:
        """Forgets a job that failed to start, or records `left_chat` on it, the chat it could
        not delete, so the sweep deletes that chat. Best effort, so the start's own error
        is the one raised.
        """
        try:
            if left_chat is None:
                await self._store.forget(job_id)
            else:
                now = self._clock()
                _ = await self._store.record_chat(job_id, left_chat, at=now, delete_after=now)
        except Exception:
            _LOGGER.warning("Could not forget a job that failed to start", exc_info=True)

    async def _pin(
        self, state: JobState, source: NetworkSource, *, drawn_by: float
    ) -> NetworkSource | None:
        """A finished lead's network sealed to the drawing it was first sealed to, or None once
        its first seal found none, so a file a later research drew again never stands in for it.
        A record that cannot be read or changed seals the drawing the file holds now.
        """
        kept = await self._kept(state.chat_id, self._store.drawing(state.chat_id))
        if kept is None:
            pinned = await pin_drawing(self._upstreams.of(state.user_id), source, drawn_by=drawn_by)
            if pinned is None:
                drawing = _NO_DRAWING
            elif pinned.generated_at is None:
                return pinned
            else:
                drawing = pinned.generated_at
            kept = await self._kept(state.chat_id, self._store.keep_drawing(state.chat_id, drawing))
            if kept is None:
                return pinned
        return None if kept == _NO_DRAWING else source.model_copy(update={"generated_at": kept})

    async def _kept(self, chat_id: str, read: Awaitable[str | None]) -> str | None:
        try:
            return await read
        except Exception:
            _LOGGER.warning(
                "Could not read a job's record", extra={"chat_id": chat_id}, exc_info=True
            )
            return None

    async def _timed_out(self, chat_id: str) -> bool:
        """Ends the lease of the run whose answer a call read, so the chat keeps the answer for
        the job's later calls until the sweep deletes it, and returns whether the sweep timed the
        run out first or forgot the job, which then gives no answer. A record that cannot be read or
        changed gives the answer.
        """
        try:
            ended = await self._store.end_lease_with_answer(chat_id, at=self._clock())
        except Exception:
            _LOGGER.warning(
                "Could not update a job's record", extra={"chat_id": chat_id}, exc_info=True
            )
            return False
        return ended in {"timed out", "gone"}

    async def _update_job(self, chat_id: str, change: Awaitable[None]) -> None:
        """Makes `change` to the job of `chat_id`. A job not changed is the sweep's to deal
        with, so a failure does not fail the job.
        """
        try:
            await change
        except Exception:
            _LOGGER.warning(
                "Could not update a job's record", extra={"chat_id": chat_id}, exc_info=True
            )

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
        kind = _kind(state.request)
        network = None
        if result is not None:
            network_id = None if result.source is None else self._handles.seal(result.source)
            if (
                network_id is not None
                and self._handles.open_network(network_id, client_key=state.client_key) is None
            ):
                # A lead's research may end after its network's id expired, when it opens nothing.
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
            running_seconds=int(self._clock() - state.started_at)
            if result is None
            else result.took_seconds,
            progress=progress,
            network=network,
            next_step=_next_step(
                kind, network, people_recorded=result is None or result.people_recorded
            ),
        )


def _refusal(refusal: LeaseRefusal, *, limit: int) -> str:
    """Why a job was refused by the cap of `limit` jobs, with what the caller needs to choose
    when to try again, and nothing that names the client or the pool user.
    """
    whose = {
        "client": "Your organisation already runs",
        "server": "This server already runs, across the organisations it serves,",
        "user": "The researches about this person run in one place, which already runs",
    }[refusal.cap]
    oldest = datetime.fromtimestamp(refusal.oldest_started_at, UTC).strftime("%Y-%m-%d %H:%M UTC")
    return (
        f"{whose} as many researches as it may at once ({limit}). A research takes 30 "
        f"minutes to 2 hours, and the oldest of these started at {oldest}. Nothing is queued: "
        "try again once one of them has finished."
    )


def _person_ids(network: NetworkResult) -> list[str]:
    """The ids `network` gives a later request to name a person by: its candidates' and its
    client's.
    """
    ids = [one for candidate in network.candidates for one in (candidate.id, candidate.client_id)]
    if network.client is not None:
        ids.append(network.client.client_id)
    return [one for one in ids if one]


def _asks_more(answer: str) -> bool:
    """Whether the job's next call asks the space to finish `answer`. An answer whose block the
    models cannot read asks nothing more: its job fails on its next call.
    """
    try:
        return follow_up(answer) is not None
    except SpaceAnswerError:
        return False


def _start_failed() -> JobFailedError:
    """Logs the UpstreamError being handled, whose message names Unique's URL and quotes the
    error body, which may echo the request, and returns the error the caller gets instead.
    """
    _LOGGER.warning("Could not start a job", exc_info=True)
    return JobFailedError(_UNIQUE_FAILED)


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
        progress_id=state.progress_id,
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

    # The client a chat this call opens counts against.
    client: ClientScope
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
    """A finished job's answer, the result file of the network it is about, if any, how long
    its run took, which later reads of the answer, however late, report, and whether the person
    ids it gives were recorded, without which a research by one of them is refused.
    """

    network: NetworkResult
    source: NetworkSource | None
    took_seconds: int
    people_recorded: bool


def _next_step(kind: JobKind, network: NetworkResult | None, *, people_recorded: bool) -> str:
    if network is None:
        return (
            "The job is still running. If you have not called show_progress for this research "
            f"yet, call it once now with tool `{kind}`, the arguments you called {kind} with "
            "and this job_id, so the user sees it run. Then call get_job with this job_id, and "
            "keep calling it until status is done. Do not stop, and do not ask the user whether "
            "to go on: they asked for the result, not for progress."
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
    if network.status == "needs_choice" and not people_recorded:
        return (
            "The name fits more than one person, and the candidates' ids cannot be used. Show "
            "the user the candidates with what tells them apart, ask which one they mean, then "
            'call research_network again with person set to {"type": "name", "first_name": '
            '..., "last_name": ..., "location": ...}: the name and the town or country of the '
            "one they mean."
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


class ClientScope(BaseModel):
    """The OAuth client a call comes from, by an opaque key, and how many jobs it may run at
    once; None leaves it to the server's cap alone, as on a server without sign-in.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    key: str
    max_running_jobs: int | None


class JobStatus(BaseModel):
    """Where a job stands. While it is running, call get_job with its job_id."""

    status: Literal["running", "done"] = Field(
        description="`running`: call get_job with job_id. `done`: see network."
    )
    job_id: str = Field(
        description="Pass it to get_job while the job is running. Once it is done, get_job gives "
        "its answer again until the id expires, and makes the request again only if its chat is "
        "gone."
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
    credits: CreditsLeft | None = Field(
        default=None, description="Null on a server that does not charge credits."
    )


class JobProgress(BaseModel):
    """Where a job stands, for a caller to pass on to its client while it waits: after each poll
    that leaves it running, and once when it is done or has failed.
    """

    progress_id: str = Field(description="The id the job's progress goes by.")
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


def _kind(request: JobRequest) -> JobKind:
    return "research_lead" if isinstance(request, ResearchLead) else "research_network"


class JobFailedError(Exception):
    """The job ran but gave no result. Its message says why, for the caller."""


class TooManyJobsError(JobFailedError):
    """The client's cap or the server's is reached."""


class UnknownJobError(Exception):
    """The job id is not one this server sealed, or it has expired."""
