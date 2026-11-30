"""Aliases and their concepts, most exact first. Which answers: README, "Which concept answers"."""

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
}

_CONCEPT = re.compile(r"[a-z][a-z0-9-]*:[A-Za-z][A-Za-z0-9_]*")


def concepts_for(metric: str) -> list[str] | None:
    """The concepts that answer `metric`, an alias or a concept such as `us-gaap:Revenues`."""
    name = metric.strip()
    if name.lower() in METRIC_ALIASES:
        return METRIC_ALIASES[name.lower()]
    if _CONCEPT.fullmatch(name):
        return [name]
    return None
