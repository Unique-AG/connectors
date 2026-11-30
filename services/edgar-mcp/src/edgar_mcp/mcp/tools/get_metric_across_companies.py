from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.upstream import Upstream


@tool(
    title="Get Metric Across Companies",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("metric", "period", "unit", "order", "limit")
async def get_metric_across_companies(
    *,
    metric: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
        Field(
            description="An alias such as `revenue`, `net_income` or `total_assets`, as "
            "get_financials takes, or an XBRL concept such as `us-gaap:Revenues`. find_metrics "
            "lists both."
        ),
    ],
    period: Annotated[
        str,
        StringConstraints(strip_whitespace=True, pattern=r"^CY\d{4}(Q[1-4]I?)?$"),
        Field(
            description="A calendar year such as `CY2025` or quarter such as `CY2025Q3` for a "
            "flow (revenue, net income, cash flow); a quarter's end such as `CY2025Q4I` for a "
            "balance-sheet figure."
        ),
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
) -> contexts.MetricAcrossCompaniesResult:
    """Rank every company that reported a figure to the SEC for one calendar period, such as the
    largest companies by revenue for 2025, each linked to the filing that reported it.

    Figures are as each company reported them for its own fiscal period closest to the calendar
    one, unscaled. For one company's figures over several periods, use get_financials. Cite each
    figure by its own link.
    """
    try:
        return await contexts.get_metric_across_companies(
            upstream=upstream, metric=metric, period=period, unit=unit, order=order, limit=limit
        )
    except contexts.UnknownMetricError as error:
        raise ToolError(str(error)) from error
