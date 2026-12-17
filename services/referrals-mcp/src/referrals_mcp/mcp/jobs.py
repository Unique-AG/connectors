import asyncio

from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_board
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
    board = get_board(ctx)
    board.start(request)
    try:
        return await jobs.start(request, to_end=ctx.is_background_task, on_progress=_reporter(ctx))
    except contexts.JobFailedError as error:
        # Also when the job failed before it had a chat to report from.
        board.record(request, ProgressView(stage="failed", message=STOPPED))
        # `from None`: the space caused it, and the job has logged a failure.
        raise ToolError(str(error)) from None
    except asyncio.CancelledError:
        board.record(request, ProgressView(stage="failed", message=STOPPED))
        raise


async def get_job(jobs: contexts.Jobs, job_id: str, ctx: Context) -> contexts.JobStatus:
    try:
        return await jobs.get(job_id, on_progress=_reporter(ctx))
    except (contexts.JobFailedError, contexts.UnknownJobError) as error:
        raise ToolError(str(error)) from None


def _reporter(ctx: Context) -> contexts.OnProgress:
    board = get_board(ctx)

    async def report(progress: contexts.JobProgress) -> None:
        view = ProgressView(
            stage=progress.stage,
            message=progress.message,
            steps=progress.steps,
            network_id=progress.network_id,
        )
        board.record(progress.request, view)
        await ctx.report_progress(progress.waited_seconds, message=progress.message)

    return report
