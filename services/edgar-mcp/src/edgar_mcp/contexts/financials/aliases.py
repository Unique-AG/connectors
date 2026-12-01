"""Aliases and their concepts, most exact first. Which answers: README, "Which concept answers"."""

from enum import StrEnum
import re

METRIC_ALIASES: dict[str, list[str]] = {
    "revenue": [
        "us-gaap:Revenues",
        # A bank's total; it may report contract revenue too, for its fees alone.
        "us-gaap:RevenuesNetOfInterestExpense",
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        "us-gaap:RevenueFromContractWithCustomerIncludingAssessedTax",
        "us-gaap:SalesRevenueNet",
        "ifrs-full:Revenue",
    ],
    "net_income": [
        "us-gaap:NetIncomeLoss",
        "us-gaap:NetIncomeLossAvailableToCommonStockholdersBasic",
        "ifrs-full:ProfitLossAttributableToOwnersOfParent",
        "ifrs-full:ProfitLoss",
    ],
    "operating_income": ["us-gaap:OperatingIncomeLoss"],
    "gross_profit": ["us-gaap:GrossProfit", "ifrs-full:GrossProfit"],
    "eps_diluted": [
        "us-gaap:EarningsPerShareDiluted",
        "us-gaap:EarningsPerShareBasicAndDiluted",
        "ifrs-full:DilutedEarningsLossPerShare",
    ],
    "eps_basic": [
        "us-gaap:EarningsPerShareBasic",
        "us-gaap:EarningsPerShareBasicAndDiluted",
        "ifrs-full:BasicEarningsLossPerShare",
    ],
    "total_assets": ["us-gaap:Assets", "ifrs-full:Assets"],
    "total_liabilities": ["us-gaap:Liabilities", "ifrs-full:Liabilities"],
    "equity": [
        "us-gaap:StockholdersEquity",
        "us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "ifrs-full:Equity",
    ],
    "cash": [
        "us-gaap:CashAndCashEquivalentsAtCarryingValue",
        "us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "ifrs-full:CashAndCashEquivalents",
    ],
    "operating_cash_flow": [
        "us-gaap:NetCashProvidedByUsedInOperatingActivities",
        "ifrs-full:CashFlowsFromUsedInOperatingActivities",
    ],
    "capex": [
        "us-gaap:PaymentsToAcquirePropertyPlantAndEquipment",
        "us-gaap:PaymentsToAcquireProductiveAssets",
        "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
    ],
    "r_and_d": [
        "us-gaap:ResearchAndDevelopmentExpense",
        "us-gaap:ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
        "ifrs-full:ResearchAndDevelopmentExpense",
    ],
    "shares_outstanding": ["dei:EntityCommonStockSharesOutstanding"],
    "cost_of_revenue": [
        "us-gaap:CostOfRevenue",
        "us-gaap:CostOfGoodsAndServicesSold",
        "us-gaap:CostOfGoodsSold",
        "ifrs-full:CostOfSales",
    ],
    "sga": [
        "us-gaap:SellingGeneralAndAdministrativeExpense",
        "ifrs-full:SellingGeneralAndAdministrativeExpense",
    ],
    "interest_expense": [
        "us-gaap:InterestExpense",
        "us-gaap:InterestExpenseNonoperating",
        "us-gaap:InterestExpenseDebt",
        "ifrs-full:FinanceCosts",
    ],
    "income_tax": [
        "us-gaap:IncomeTaxExpenseBenefit",
        "ifrs-full:IncomeTaxExpenseContinuingOperations",
    ],
    "shares_diluted": [
        "us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding",
        "ifrs-full:AdjustedWeightedAverageShares",
    ],
    "receivables": [
        "us-gaap:AccountsReceivableNetCurrent",
        "us-gaap:ReceivablesNetCurrent",
        "ifrs-full:TradeAndOtherCurrentReceivables",
    ],
    "inventory": ["us-gaap:InventoryNet", "ifrs-full:Inventories"],
    "current_assets": ["us-gaap:AssetsCurrent", "ifrs-full:CurrentAssets"],
    "ppe_net": [
        "us-gaap:PropertyPlantAndEquipmentNet",
        "us-gaap:PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAsset"
        "AfterAccumulatedDepreciationAndAmortization",
        "ifrs-full:PropertyPlantAndEquipment",
    ],
    "goodwill": ["us-gaap:Goodwill", "ifrs-full:Goodwill"],
    "payables": [
        "us-gaap:AccountsPayableCurrent",
        "us-gaap:AccountsPayableAndAccruedLiabilitiesCurrent",
        "ifrs-full:TradeAndOtherCurrentPayables",
    ],
    "current_liabilities": ["us-gaap:LiabilitiesCurrent", "ifrs-full:CurrentLiabilities"],
    "long_term_debt": [
        "us-gaap:LongTermDebtNoncurrent",
        "us-gaap:LongTermDebt",
        "ifrs-full:NoncurrentPortionOfNoncurrentBorrowings",
        "ifrs-full:LongtermBorrowings",
    ],
    "d_and_a": [
        "us-gaap:DepreciationDepletionAndAmortization",
        "us-gaap:DepreciationAndAmortization",
        "us-gaap:DepreciationAmortizationAndAccretionNet",
        "ifrs-full:DepreciationAndAmortisationExpense",
    ],
    "stock_compensation": [
        "us-gaap:ShareBasedCompensation",
        "us-gaap:AllocatedShareBasedCompensationExpense",
        "ifrs-full:AdjustmentsForSharebasedPayments",
    ],
    "investing_cash_flow": [
        "us-gaap:NetCashProvidedByUsedInInvestingActivities",
        "ifrs-full:CashFlowsFromUsedInInvestingActivities",
    ],
    "financing_cash_flow": [
        "us-gaap:NetCashProvidedByUsedInFinancingActivities",
        "ifrs-full:CashFlowsFromUsedInFinancingActivities",
    ],
    "dividends_paid": [
        "us-gaap:PaymentsOfDividends",
        "us-gaap:PaymentsOfDividendsCommonStock",
        "ifrs-full:DividendsPaidClassifiedAsFinancingActivities",
    ],
    "buybacks": [
        "us-gaap:PaymentsForRepurchaseOfCommonStock",
        "ifrs-full:PaymentsToAcquireOrRedeemEntitysShares",
    ],
}


class Statement(StrEnum):
    INCOME = "income"
    BALANCE_SHEET = "balance_sheet"
    CASH_FLOW = "cash_flow"


# A statement as a fixed list of aliases: company facts do not say which concepts a company puts
# on which statement.
STATEMENT_METRICS: dict[Statement, list[str]] = {
    Statement.INCOME: [
        "revenue",
        "cost_of_revenue",
        "gross_profit",
        "r_and_d",
        "sga",
        "operating_income",
        "interest_expense",
        "income_tax",
        "net_income",
        "eps_basic",
        "eps_diluted",
        "shares_diluted",
    ],
    Statement.BALANCE_SHEET: [
        "cash",
        "receivables",
        "inventory",
        "current_assets",
        "ppe_net",
        "goodwill",
        "total_assets",
        "payables",
        "current_liabilities",
        "long_term_debt",
        "total_liabilities",
        "equity",
    ],
    Statement.CASH_FLOW: [
        "operating_cash_flow",
        "d_and_a",
        "stock_compensation",
        "capex",
        "investing_cash_flow",
        "dividends_paid",
        "buybacks",
        "financing_cash_flow",
    ],
}

# Contract revenue leaves out interest income (ASC 606): at a bank or lender, it is fees alone.
BANK_FEES_ONLY = frozenset(
    {
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        "us-gaap:RevenueFromContractWithCustomerIncludingAssessedTax",
    }
)
INTEREST_INCOME = ("us-gaap:InterestAndDividendIncomeOperating", "us-gaap:InterestIncomeExpenseNet")
# Only a bank-format income statement reports it.
NONINTEREST_INCOME = "us-gaap:NoninterestIncome"

# Concepts an alias falls back to that measure something else, and what.
FALLBACK_CAVEATS = {
    "us-gaap:NetIncomeLossAvailableToCommonStockholdersBasic": "is after preferred dividends",
    "ifrs-full:ProfitLoss": "includes the share of non-controlling interests",
    "us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": (
        "includes non-controlling interests"
    ),
    "us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents": (
        "includes restricted cash"
    ),
    "us-gaap:PaymentsToAcquireProductiveAssets": "includes intangible and other productive assets",
    "us-gaap:EarningsPerShareBasicAndDiluted": "is one figure for basic and diluted",
    "us-gaap:AccountsPayableAndAccruedLiabilitiesCurrent": "includes accrued liabilities",
    "us-gaap:LongTermDebt": "includes the part due within a year",
    "us-gaap:InterestExpenseNonoperating": "is the interest outside operating income",
    "us-gaap:DepreciationAmortizationAndAccretionNet": "includes accretion",
}

# Revenue's concepts may hold a part under one and the whole under a later one, as a railroad that
# tagged one segment's revenue as its total: README, "Part tagged as the whole".
_PARTS_OF_A_WHOLE = frozenset(METRIC_ALIASES["revenue"])
_WHOLE_TO_PART = 3
# Figures that are a thousand or a million times each other, within 1%, are one figure tagged in
# the wrong scale, not a part and its whole.
_SCALE_SLIPS = (1_000, 1_000_000)
_SCALE_SLIP_TOLERANCE = 0.01

_CONCEPT = re.compile(r"[a-z][a-z0-9-]*:[A-Za-z][A-Za-z0-9_]*")


def concepts_for(metric: str) -> list[str] | None:
    """The concepts that answer `metric`, an alias or a concept such as `us-gaap:Revenues`."""
    name = metric.strip()
    if name.lower() in METRIC_ALIASES:
        return METRIC_ALIASES[name.lower()]
    if _CONCEPT.fullmatch(name):
        return [name]
    return None


def holds_parts(concepts: list[str]) -> bool:
    """Whether a later of `concepts` may hold the whole of an earlier one's part."""
    return len(concepts) > 1 and _PARTS_OF_A_WHOLE.issuperset(concepts)


def is_whole_of(part: float, whole: float) -> bool:
    """Whether `whole`, under a later concept, is the whole of which `part` holds a part."""
    return part > 0 and _WHOLE_TO_PART * part <= whole and not is_scale_slip(part, whole)


def is_scale_slip(one: float, other: float) -> bool:
    """Whether the two figures are one tagged in the wrong scale: a thousand or a million times."""
    if one == 0 or other == 0 or (one > 0) != (other > 0):
        return False
    ratio = max(abs(one), abs(other)) / min(abs(one), abs(other))
    return any(abs(ratio - slip) <= slip * _SCALE_SLIP_TOLERANCE for slip in _SCALE_SLIPS)
