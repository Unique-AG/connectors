from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_persistence
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.mcp.inputs.company import Company
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import Upstream


@tool(
    title="Get Financials",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
async def get_financials(
    *,
    companies: Annotated[
        list[Company], Field(min_length=1, max_length=25, description="1 to 25 tickers or CIKs.")
    ],
    metrics: Annotated[
        list[str],
        Field(
            min_length=1,
            max_length=10,
            description="1 to 10 metrics: an alias (revenue, net_income, operating_income, "
            "gross_profit, eps_diluted, eps_basic, total_assets, total_liabilities, equity, "
            "cash, operating_cash_flow, capex, r_and_d, shares_outstanding) or an XBRL concept "
            "such as `us-gaap:ResearchAndDevelopmentExpense`, which find_metrics lists.",
        ),
    ],
    period_type: Annotated[
        contexts.PeriodType,
        Field(
            description="`annual` for fiscal years, from 10-K, 20-F and 40-F filings; "
            "`quarterly` for fiscal quarters as reported in 10-Qs, which have no fourth quarter."
        ),
    ] = contexts.PeriodType.ANNUAL,
    periods: Annotated[
        int,
        Field(
            ge=1,
            le=20,
            description="How many of the most recent periods to return. One call gives at most "
            "150 figures: companies × metrics × periods.",
        ),
    ] = 3,
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
) -> contexts.GetFinancialsResult:
    """Figures companies reported to the SEC, per fiscal year or quarter: cite each by its link."""
    try:
        return await contexts.get_financials(
            upstream=upstream,
            persistence=persistence,
            companies=companies,
            metrics=metrics,
            period_type=period_type,
            periods=periods,
        )
    except (contexts.UnknownMetricError, contexts.TooManyValuesError) as error:
        # Without its cause, a mistake in the arguments is logged as a warning, not an error.
        raise ToolError(str(error)) from None
