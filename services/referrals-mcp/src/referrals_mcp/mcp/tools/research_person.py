# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00
from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_types import ToolAnnotations

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.person import FirstName
from referrals_mcp.mcp.inputs.person import LastName
from referrals_mcp.mcp.inputs.person import Location
from referrals_mcp.mcp.jobs import start_job


@tool(
    title="Research Person in Public Sources",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=False, open_world_hint=True),
    # A client that negotiated the tasks extension gets a task handle and polls it itself. Any
    # other client polls get_job.
    task=TaskConfig(mode="optional"),
)
async def research_person(
    *,
    first_name: FirstName,
    last_name: LastName,
    location: Location,
    jobs: contexts.Jobs = Depends(get_jobs),
    ctx: Context = CurrentContext(),
) -> contexts.JobStatus:
    """Research a person in public web sources and get a due-diligence report: identity and
    roles, PEP status, sanctions and watchlists, adverse media, wealth coherence and public
    profiles, each finding with its source.

    Use it, not a web search, whenever the user asks to research, look up, check, screen or vet
    a named person, or asks whether they are a PEP, sanctioned or in the news: it searches the
    web itself. "Research Jane Smith from Zurich" is first_name `Jane`, last_name `Smith` and
    location `Zurich`; middle names go in first_name. When the user names no place, ask them
    for one.

    A report takes several minutes. When the client supports MCP tasks it runs this tool as a
    background task and returns the finished report. Otherwise the call waits up to about 20
    seconds; while status is `running`, call get_job with the job_id straight away, and keep
    calling until status is `done`. Never stop polling early and never ask the user whether to
    keep going: only answer them once you have the report or a tool returns an error.
    """
    subject = contexts.Subject(first_name=first_name, last_name=last_name, location=location)
    return await start_job(jobs, contexts.ResearchPerson(subject=subject), ctx)
