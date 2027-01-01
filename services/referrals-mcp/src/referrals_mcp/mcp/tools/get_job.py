from typing import Annotated

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from referrals_mcp import contexts
from referrals_mcp.mcp import jobs as job_calls
from referrals_mcp.mcp.dependencies import get_jobs


@tool(
    title="Get a Job's Result",
    # Not read-only: it can ask the research to go on, and stops one that failed.
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
    ),
)
async def get_job(
    *,
    job_id: Annotated[
        str,
        Field(
            pattern=r"^[A-Za-z0-9_-]+={0,2}$",
            max_length=16384,
            description="The job_id a research tool or an earlier get_job returned.",
        ),
    ],
    jobs: contexts.Jobs = Depends(get_jobs),
    ctx: Context = CurrentContext(),
) -> contexts.JobStatus:
    """Wait for a job a research tool started (research_network, research_lead, research_news),
    and get its result once it is done.

    Each call waits up to about 20 seconds. While status is `running`, call it again straight
    away, and keep calling until status is `done`; then follow the result's next_step. Never
    stop early and never ask the user whether to keep going. Do not call it again once status is
    `done`: the job has ended, and its result is already in this answer. An error is final too:
    calling again with the same job_id gives the same error. It says whether a new research may
    work.
    """
    return await job_calls.get_job(jobs, job_id, ctx)
