from typing import Annotated

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_report_jobs

# One line of visible text. A name or a place never needs a control character, a line or
# paragraph separator, or a bidirectional override, which could hide text from a reviewer.
_ONE_LINE = r"^[^\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]+$"
# The ids this server hands out.
_JOB_ID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

type _NamePart = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=_ONE_LINE)
]


@tool(
    title="Research Person in Public Sources",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=False, open_world_hint=True),
    # A client that negotiated the tasks extension gets a task handle and polls it itself. Any
    # other client calls the tool as before, so the polling below stays the default.
    task=TaskConfig(mode="optional"),
)
@trace_arguments("job_id")
async def research_person(
    *,
    first_name: Annotated[
        _NamePart,
        Field(description="The person's first name, with any middle names, e.g. `Jane`."),
    ],
    last_name: Annotated[_NamePart, Field(description="The person's last name, e.g. `Smith`.")],
    location: Annotated[
        _NamePart,
        Field(
            description="Where the person lives or works, as the user gave it: a city, a region "
            "or a country, e.g. `Zurich, Switzerland`."
        ),
    ],
    job_id: Annotated[
        str | None,
        Field(
            pattern=_JOB_ID,
            description="Leave it out to start a report. While a report is running, pass the "
            "job_id it returned, with the same three fields, to get it.",
        ),
    ] = None,
    jobs: contexts.ReportJobs = Depends(get_report_jobs),
    ctx: Context = CurrentContext(),
) -> contexts.ReportStatus:
    """Research a person in public web sources and get a due-diligence report: identity and
    roles, PEP status, sanctions and watchlists, adverse media, wealth coherence and public
    profiles, each finding with its source.

    Use it, not a web search, whenever the user asks to research, look up, check, screen or vet
    a named person, or asks whether they are a PEP, sanctioned or in the news: it searches the
    web itself. "Research Jane Smith from Zurich" is first_name `Jane`, last_name `Smith` and
    location `Zurich`; middle names go in first_name. When the user names no place, ask them
    for one.

    A report takes several minutes. When the client supports MCP tasks it runs this tool as a
    background task and returns the finished report: call it once, with job_id left out, and
    wait for the result. Otherwise each call waits up to about 20 seconds for the report. While
    status is `running`, call again straight away with the job_id and the same first_name,
    last_name and location, and keep calling until status is `done`; then show the report. Never
    stop polling early and never ask the user whether to keep going: the user wants the finished
    report, so only answer them once you have it or the tool returns an error. If the result says
    `restarted`, the earlier job was lost and started again under the same job_id.
    """
    subject = contexts.Subject(first_name=first_name, last_name=last_name, location=location)
    # `from None`: the space or the caller caused these, so they are logged as warnings. The
    # job has already logged a failure's cause.
    try:
        if ctx.is_background_task:
            return await jobs.run_to_end(subject=subject)
        return await jobs.request(subject=subject, job_id=job_id)
    except contexts.ReportFailedError as error:
        raise ToolError(f"{error} Leave job_id out to start a new report.") from None
    except (contexts.ReportsBusyError, contexts.JobMismatchError) as error:
        raise ToolError(str(error)) from None
