from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context

from referrals_mcp import contexts


async def start_job(
    jobs: contexts.Jobs,
    request: contexts.Subject | contexts.NetworkRequest,
    ctx: Context,
) -> contexts.JobStatus:
    """Starts the job a tool asks for. A client that runs the tool as an MCP task gets the
    finished result; any other client gets a job id to poll with get_job.
    """
    try:
        return await jobs.start(request, to_end=ctx.is_background_task)
    except (contexts.JobFailedError, contexts.JobsBusyError) as error:
        # `from None`: the space or the load caused these, and the job has logged a failure.
        raise ToolError(str(error)) from None


async def get_job(jobs: contexts.Jobs, job_id: str) -> contexts.JobStatus:
    try:
        return await jobs.get(job_id)
    except (contexts.JobFailedError, contexts.UnknownJobError) as error:
        raise ToolError(str(error)) from None
