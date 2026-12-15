from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field

from referrals_mcp import contexts
from referrals_mcp.mcp import jobs as job_calls
from referrals_mcp.mcp.dependencies import get_jobs


@tool(
    title="Get a Job's Result",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False),
)
@trace_arguments("job_id")
async def get_job(
    *,
    job_id: Annotated[
        str,
        Field(
            pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
            description="The job_id a research tool returned.",
        ),
    ],
    jobs: contexts.Jobs = Depends(get_jobs),
) -> contexts.JobStatus:
    """Wait for a job research_person, research_network, get_network or research_lead started,
    and get its result once it is done.

    Each call waits up to about 20 seconds. While status is `running`, call it again straight
    away, and keep calling until status is `done`; then follow the result's next_step. Never
    stop early and never ask the user whether to keep going.
    """
    return await job_calls.get_job(jobs, job_id)
