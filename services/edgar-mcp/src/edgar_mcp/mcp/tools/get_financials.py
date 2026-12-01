from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_persistence
from edgar_mcp.mcp.dependencies import get_recent_filers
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
        list[str] | None,
        Field(
            min_length=1,
            max_length=10,
            description="1 to 10 metrics, or omit for a `statement`: an alias (revenue, "
            "cost_of_revenue, gross_profit, r_and_d, sga, operating_income, interest_expense, "
            "income_tax, net_income, eps_basic, eps_diluted, shares_diluted, cash, receivables, "
            "inventory, current_assets, ppe_net, goodwill, total_assets, payables, "
            "current_liabilities, long_term_debt, total_liabilities, equity, "
            "operating_cash_flow, d_and_a, stock_compensation, capex, investing_cash_flow, "
            "dividends_paid, buybacks, financing_cash_flow, shares_outstanding) or an XBRL "
            "concept such as `us-gaap:ResearchAndDevelopmentExpense`, which find_metrics lists.",
        ),
    ] = None,
    statement: Annotated[
        contexts.Statement | None,
        Field(
            description="A whole statement instead of `metrics`: `income`, `balance_sheet` or "
            "`cash_flow`, as a fixed list of the aliases above."
        ),
    ] = None,
    period_type: Annotated[
        contexts.PeriodType,
        Field(
            description="`annual` for fiscal years, from 10-K, 20-F and 40-F filings; "
            "`quarterly` for fiscal quarters, the fourth and year-to-date cash flows derived; "
            "`ttm` for the trailing twelve months to each quarter, balances as at its end."
        ),
    ] = contexts.PeriodType.ANNUAL,
    periods: Annotated[
        int,
        Field(
            ge=1,
            le=20,
            description="How many of the most recent periods to return. One call gives at most "
            "150 figures: companies × metrics × periods, a statement counting as its metrics.",
        ),
    ] = 3,
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
    recent: contexts.RecentFilers = Depends(get_recent_filers),
) -> contexts.GetFinancialsResult:
    """Figures companies reported to the SEC, per year, quarter or TTM: cite each by its link."""
    if (metrics is None) == (statement is None):
        raise ToolError("Give either `metrics` or `statement`, not both and not neither.")
    try:
        return await contexts.get_financials(
            upstream=upstream,
            persistence=persistence,
            recent=recent,
            companies=companies,
            metrics=metrics,
            statement=statement,
            period_type=period_type,
            periods=periods,
        )
    except (contexts.UnknownMetricError, contexts.TooManyValuesError) as error:
        # Without its cause, a mistake in the arguments is logged as a warning, not an error.
        raise ToolError(str(error)) from None
