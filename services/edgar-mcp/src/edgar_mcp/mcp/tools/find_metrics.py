from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_persistence
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.mcp.inputs.company import Company
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import Upstream


@tool(
    title="Find Metrics",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("limit")
async def find_metrics(
    *,
    company: Annotated[
        Company | None,
        Field(description="A ticker or CIK. Leave it out to list only the aliases."),
    ] = None,
    query: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
        Field(description="Words to match in names and labels, e.g. `research`, `lease`."),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=50, description="How many concepts to list.")] = 25,
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
) -> contexts.FindMetricsResult:
    """List the metrics get_financials takes: the aliases (`revenue`, `net_income`, …) and,
    for a company, every XBRL concept it reports, with the years each covers.

    Call it before get_financials when a metric is not an alias, or get_financials says the
    company does not report it. This is a lookup, not a source: do not cite its results.
    """
    return await contexts.find_metrics(
        upstream=upstream, persistence=persistence, company=company, query=query, limit=limit
    )
