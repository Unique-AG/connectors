import asyncio

from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_board
from referrals_mcp.mcp.dependencies import get_caller
from referrals_mcp.mcp.dependencies import get_client
from referrals_mcp.mcp.progress import ProgressView
from referrals_mcp.mcp.progress import STOPPED


async def start_job(
    jobs: contexts.Jobs, request: contexts.JobRequest, ctx: Context
) -> contexts.JobStatus:
    """Starts the job a tool asks for. A client that runs the tool as an MCP task gets the
    finished result, and the job's progress as the task's status message; any other client
    gets a job id to poll with get_job, and progress notifications when it asks for them. The
    progress view reads the progress from the board either way.
    """
    board, caller = get_board(ctx), get_caller(ctx)
    # The ids the job goes by on the board, set once the limits admit it, when it always has a
    # progress id: a refused call leaves the board as it was.
    ids: list[str] = []

    def mark_started(progress_id: str) -> None:
        ids.extend(_ids(progress_id, ctx))
        board.start(caller, ids)

    try:
        return await jobs.start(
            request,
            client=get_client(ctx),
            to_end=ctx.is_background_task,
            on_progress=_reporter(ctx),
            on_admitted=mark_started,
        )
    except contexts.JobFailedError as error:
        if ids:
            # Also when the job failed before it had a chat to report from.
            board.record(caller, ids, ProgressView(stage="failed", message=STOPPED))
        # `from None`: the space caused it, and the job has logged a failure.
        raise ToolError(str(error)) from None
    except asyncio.CancelledError:
        if ids:
            board.record(caller, ids, ProgressView(stage="failed", message=STOPPED))
        raise


async def get_job(jobs: contexts.Jobs, job_id: str, ctx: Context) -> contexts.JobStatus:
    try:
        return await jobs.get(job_id, client=get_client(ctx), on_progress=_reporter(ctx))
    except (contexts.JobFailedError, contexts.UnknownJobError) as error:
        raise ToolError(str(error)) from None


def _reporter(ctx: Context) -> contexts.OnProgress:
    board, caller = get_board(ctx), get_caller(ctx)

    async def report(progress: contexts.JobProgress) -> None:
        view = ProgressView(
            stage=progress.stage,
            message=progress.message,
            steps=progress.steps,
            network_id=progress.network_id,
        )
        board.record(caller, _ids(progress.progress_id, ctx), view)
        await ctx.report_progress(progress.waited_seconds, message=progress.message)

    return report


def _ids(progress_id: str | None, ctx: Context) -> tuple[str, ...]:
    """The ids a job goes by for show_progress: its progress id, which its job_id opens to, and
    the id of the task it runs as, if it runs as one. None for a job id sealed before jobs had a
    progress id.
    """
    return tuple(job for job in (progress_id, ctx.task_id) if job is not None)
