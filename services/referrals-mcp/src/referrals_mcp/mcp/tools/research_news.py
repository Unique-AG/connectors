from datetime import date
from datetime import datetime
from datetime import timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_types import ToolAnnotations
from pydantic import Field

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.person import client_of
from referrals_mcp.mcp.inputs.person import Person
from referrals_mcp.mcp.jobs import start_job

# Where the space's skill reads what day it is.
_SPACE_TIMEZONE = ZoneInfo("Europe/Zurich")


@tool(
    title="Research the News around a Person",
    # The space keeps who the person is, which a later request names by the result's id.
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
    ),
    # No view, as research_network has none.
    task=TaskConfig(mode="optional", poll_interval=timedelta(seconds=10)),
)
async def research_news(
    *,
    person: Person,
    since: Annotated[
        date | None,
        Field(
            description="Only what happened on this day or later, YYYY-MM-DD, e.g. the day the "
            "user last met the person. A year back when left out. Never a day ahead."
        ),
    ] = None,
    minutes: Annotated[
        int | None,
        Field(ge=1, le=60, description="How long the research may run. 10 when left out."),
    ] = None,
    jobs: contexts.Jobs = Depends(get_jobs),
    ctx: Context = CurrentContext(),
) -> contexts.JobStatus:
    """Research the news around a person: find out who they are, then what has happened lately
    to them and at their companies, boards and foundations, above all what may bring them money
    or move it, for example the sale of a company or a stake, a new investor or a listing.

    It is how a relationship manager at a bank or wealth manager keeps up with a client or
    prepares to talk to one. It reads public web pages and public registers only, every finding
    links its pages, bad news counts too, and nothing contacts anyone.

    Use it, not a web search, whenever the user asks what is new with a person, for the news on
    them or their companies, or what has happened since they last met: it searches the web
    itself, tells namesakes apart, and looks at the person's companies too, where most news
    never names them, so call it straight away rather than looking the person up first. For who
    the person knows, use research_network. "What is new with Jane Smith in Zurich since
    October?" is person `{"type": "name", "first_name": "Jane", "last_name": "Smith",
    "location": "Zurich"}` and since the first of that October; when the user names no place,
    ask them for one. Use `{"type": "id", "client_id": ...}` only with an id an earlier result
    gave, of this tool or of research_network. When the name fits several people the result's
    status is `needs_choice`: ask the user which candidate they mean and call again with that
    candidate's id.

    The research takes a few minutes. As soon as the call comes back, as a background task or
    with a job_id, call show_progress once with `research_news`, the same arguments and the
    task's `taskId` or the job_id, copied exactly as the call gave it and never made up, so the
    user sees it run. With a background task, then end your turn: the result comes when the task
    ends. With a job_id, call get_job with it straight away, and keep calling until status is
    `done`, without asking the user whether to go on. Once it is done, answer the user from the
    result's news, with the links to the pages. It has no network, so show no map.

    When as many researches run as the server allows, the call is refused rather than queued,
    with when the oldest of them started. Tell the user, and let them say when to try again.
    """
    if since is not None and since > datetime.now(_SPACE_TIMEZONE).date():
        raise ToolError("since is a day ahead. Pass today or an earlier day, or leave it out.")
    request = contexts.ResearchNews(client=client_of(person), since=since, minutes=minutes)
    return await start_job(jobs, request, ctx)
