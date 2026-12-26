import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import credits_left
from referrals_mcp.mcp.dependencies import get_board
from referrals_mcp.mcp.dependencies import get_caller
from referrals_mcp.mcp.dependencies import get_client
from referrals_mcp.mcp.dependencies import get_credits
from referrals_mcp.mcp.progress import ProgressView
from referrals_mcp.mcp.progress import ResearchTool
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
    tool: ResearchTool = (
        "research_lead" if isinstance(request, contexts.ResearchLead) else "research_network"
    )
    # A task is on the board from its start, so show_progress can refuse an id that is none.
    if ctx.task_id is not None:
        board.start(caller, [ctx.task_id], tool=tool)
    # The ids the job goes by on the board, set once the limits admit it, when it has a progress
    # id. A task the limits refused still ends on the board under its own id.
    ids: list[str] = []

    def mark_started(progress_id: str) -> None:
        ids.extend(_ids(progress_id, ctx))
        board.start(caller, ids, tool=tool)

    def mark_stopped() -> None:
        stopped = ids or ([] if ctx.task_id is None else [ctx.task_id])
        if stopped:
            board.record(caller, stopped, ProgressView(stage="failed", message=STOPPED))

    try:
        status = await jobs.start(
            request,
            client=get_client(ctx),
            to_end=ctx.is_background_task,
            on_progress=_reporter(ctx),
            on_admitted=mark_started,
        )
        return status.model_copy(update={"credits": await credits_left(ctx, tool=status.kind)})
    except contexts.JobFailedError as error:
        # Also when the job failed before it had a chat to report from, or was refused.
        mark_stopped()
        # `from None`: the space caused it, and the job has logged a failure.
        raise ToolError(str(error)) from None
    except asyncio.CancelledError:
        mark_stopped()
        raise


async def get_job(jobs: contexts.Jobs, job_id: str, ctx: Context) -> contexts.JobStatus:
    try:
        status = await jobs.get(job_id, client=get_client(ctx), on_progress=_reporter(ctx))
        return status.model_copy(update={"credits": await credits_left(ctx, tool=status.kind)})
    except (contexts.JobFailedError, contexts.UnknownJobError) as error:
        raise ToolError(str(error)) from None


@asynccontextmanager
async def refunded_when_failed(tool: str, ctx: Context) -> AsyncGenerator[None]:
    """Closes the charge of a call of `tool` that runs as a background task when it ends, giving
    the cost back when it fails. The middleware that charged it only saw the task start, and
    closes any other call's charge.
    """
    charged = get_credits(ctx)
    task_id = ctx.task_id
    if charged is None or task_id is None or not charged.cost(tool):
        yield
        return
    failed = False
    try:
        yield
    except Exception:
        failed = True
        raise
    finally:
        await charged.end_task(task_id, give_back=failed)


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


def _ids(progress_id: str, ctx: Context) -> tuple[str, ...]:
    """The ids a job goes by for show_progress: its progress id and its task id, if any."""
    return (progress_id,) if ctx.task_id is None else (progress_id, ctx.task_id)
