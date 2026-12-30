import asyncio
from pathlib import Path
from typing import Annotated

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.resources import resource
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import JsonValue

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import credits_left
from referrals_mcp.mcp.dependencies import get_board
from referrals_mcp.mcp.dependencies import get_caller
from referrals_mcp.mcp.dependencies import get_client
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.progress import ProgressBoard
from referrals_mcp.mcp.progress import ProgressView
from referrals_mcp.mcp.progress import ResearchTool
from referrals_mcp.mcp.progress import takes_arguments
from referrals_mcp.mcp.views import RESEARCH_VIEW_URI
from referrals_mcp.mcp.views import tool_view_meta
from referrals_mcp.mcp.views import view_resource_meta

_APP_PATH = Path(__file__).parents[1] / "apps" / "research.html"


@tool(
    title="Show a Research's Progress",
    annotations=ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
    output_schema=ProgressView.model_json_schema(),
    # The model calls it once to open the view; the view then calls it to follow the job.
    meta=tool_view_meta(),
)
async def show_progress(
    *,
    tool: Annotated[
        ResearchTool,
        Field(description="The research tool you called, e.g. `research_network`."),
    ],
    arguments: Annotated[
        dict[str, JsonValue],
        Field(description="The arguments you called it with, exactly as you passed them."),
    ],
    job_id: Annotated[
        str | None,
        Field(
            description="The job_id the research came back with, when it gave one. Pass this or "
            "task_id."
        ),
    ] = None,
    task_id: Annotated[
        str | None,
        Field(
            description="The `taskId` of the background task the research runs as, copied "
            "exactly as the research call gave it, when it runs as one. Pass this or job_id."
        ),
    ] = None,
    jobs: contexts.Jobs = Depends(get_jobs),
    board: ProgressBoard = Depends(get_board),
    ctx: Context = CurrentContext(),
) -> ToolResult:
    """Show the user the progress of a research: a card with its steps and the time it has run,
    which updates by itself until the research ends.

    Call it once, as soon as research_network or research_lead comes back, as a background task
    or with a job_id, with that tool's name, the same arguments, and the task's `taskId` or the
    job_id, copied exactly as that call gave it; never make one up. Never call it after the
    research's result.
    """
    client = get_client(ctx)
    if not takes_arguments(tool, arguments, jobs, client=client):
        raise ToolError(
            f"These are not arguments {tool} takes. Call show_progress with the arguments you "
            f"called {tool} with, exactly as you passed them."
        )
    if job_id is not None:
        try:
            job = jobs.progress_id_of(job_id, client=client)
            started_by = jobs.kind_of(job_id, client=client)
        except contexts.UnknownJobError as error:
            raise ToolError(str(error)) from None
    elif task_id is not None:
        job = task_id
        if not await _started(board, get_caller(ctx), task_id):
            raise ToolError(
                f"No research task of yours has the id `{task_id}`. Pass the `taskId` of the "
                f"background task {tool} started, copied exactly as that call gave it, or the "
                "job_id it came back with."
            )
        started_by = board.tool_of(get_caller(ctx), task_id)
    else:
        raise ToolError(
            f"Say which research to show: pass the job_id {tool} came back with, or the id of "
            "the background task it runs as."
        )
    view = board.read(get_caller(ctx), job)
    # A background task that failed got its credits back.
    used_by = None if view.stage == "failed" else started_by
    view = view.model_copy(update={"credits": await credits_left(ctx, tool=used_by)})
    return ToolResult(
        content="The progress is shown to the user and updates by itself. Do not call this "
        "again. With a background task, end your turn: the research's result comes when its "
        "task ends. With a job_id, keep calling get_job until its status is `done`.",
        structured_content=view.model_dump(mode="json"),
    )


async def _started(board: ProgressBoard, caller: str | None, task_id: str) -> bool:
    """Whether the task `task_id` of `caller` is on the board, waiting a moment for one the
    server's worker has not started yet: a task is created before it runs.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _TASK_START_SECONDS
    while board.read(caller, task_id).stage == "unknown":
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(0.05)
    return True


_TASK_START_SECONDS = 2


@resource(
    RESEARCH_VIEW_URI,
    name="Research view",
    mime_type="text/html;profile=mcp-app",
    meta=view_resource_meta(),
)
def research_view() -> str:
    return _APP_PATH.read_text()
