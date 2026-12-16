# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00
from fastmcp.apps import app_config_to_meta_dict
from fastmcp.apps import AppConfig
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
from referrals_mcp.mcp.progress import PROGRESS_APP_URI


@tool(
    title="Research Person in Public Sources",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=False, open_world_hint=True),
    # A client that negotiated the tasks extension gets a task handle and polls it itself. Any
    # other client polls get_job.
    task=TaskConfig(mode="optional"),
    # The progress view opens with the call and shows the job's progress until it ends.
    meta={"ui": app_config_to_meta_dict(AppConfig(resource_uri=PROGRESS_APP_URI))},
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

    It is the public-source screening a bank's relationship manager or compliance team runs on
    a client or prospect, under FATF principles: neutral and factual, with no risk rating, and a
    preliminary aid to verify against official lists before any decision.

    Use it, not a web search, whenever the user asks to research, look up, check, screen or vet
    a named person, or asks whether they are a PEP, sanctioned or in the news: it searches the
    web itself, tells namesakes apart, and checks whether the person holds or held a public
    office (PEP) or is a family member or close associate of someone who does, so call it
    straight away rather than looking the person up first. "Research Jane Smith from Zurich"
    is first_name `Jane`, last_name `Smith` and location `Zurich`; middle names go in
    first_name. When the user names no place, ask them for one.

    A report takes several minutes. When the client supports MCP tasks it runs this tool as a
    background task and returns the finished report when the task ends. As soon as the call
    comes back as a task, before its report, call show_progress with `research_person` and the
    same arguments, so the user sees it run; never after the report. Otherwise the call waits
    up to about 20 seconds; while status is `running`, call get_job with the job_id straight
    away, and keep calling until status is `done`. Never stop polling early and never ask the
    user whether to keep going: only answer them once you have the report or a tool returns an
    error.
    """
    subject = contexts.Subject(first_name=first_name, last_name=last_name, location=location)
    return await start_job(jobs, contexts.ResearchPerson(subject=subject), ctx)
