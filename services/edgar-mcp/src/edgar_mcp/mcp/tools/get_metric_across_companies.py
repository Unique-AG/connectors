from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_persistence
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import Upstream


@tool(
    title="Get Metric Across Companies",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
async def get_metric_across_companies(
    *,
    metric: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
        Field(description="An alias such as `revenue` or `net_income`, or an XBRL concept."),
    ],
    period: Annotated[
        str,
        StringConstraints(strip_whitespace=True, pattern=r"^CY\d{4}(Q[1-4]I?)?$"),
        Field(description="`CY2025` or `CY2025Q3` for a flow, `CY2025Q4I` for a balance."),
    ],
    unit: Annotated[
        str,
        StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z]{1,12}(/[A-Za-z]{1,12})?$"),
        Field(description="`USD`, or `USD/shares` for per-share figures, or `shares`."),
    ] = "USD",
    order: Annotated[
        contexts.Order, Field(description="`desc` for the largest first, `asc` for the smallest.")
    ] = contexts.Order.DESC,
    limit: Annotated[int, Field(ge=1, le=100, description="How many companies to return.")] = 20,
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
) -> contexts.MetricAcrossCompaniesResult:
    """Rank US GAAP filers by a metric for a calendar period; for one company, get_financials."""
    try:
        return await contexts.get_metric_across_companies(
            upstream=upstream,
            persistence=persistence,
            metric=metric,
            period=period,
            unit=unit,
            order=order,
            limit=limit,
        )
    except contexts.UnknownMetricError as error:
        raise ToolError(str(error)) from None
