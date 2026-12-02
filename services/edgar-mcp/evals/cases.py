"""The 40 use cases of `docs/agent-use-cases.md`, as an agent run is graded on them.

A run passes a case when it made every call in `calls` and at least one in `any_of`, called no
tool in `forbid`, made at most `budget` edgar calls, and its answer matches every pattern in
`must` and none in `must_not` (case-insensitive). With `cites`, the answer links sec.gov, and in
every case each sec.gov link it gives must appear in a tool result of the same run.

Company arguments are never matched, since `NVDA`, `1045810` and `Nvidia` are all right. The
patterns check what the use case says a good answer must say, not figures: the data changes.
"""

from typing import ClassVar, Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

type Group = Literal[
    "equity research",
    "peer comparison",
    "credit",
    "event-driven",
    "ownership",
    "kyc",
    "relationship management",
    "edge cases",
]


class ExpectedCall(BaseModel):
    """A tool call the run must make. A string argument matches ignoring case, a list argument
    matches when the call's list holds every item, an int matches exactly.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)

    tool: str
    args: dict[str, str | int | list[str]] = Field(default_factory=dict)


class UseCase(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)

    id: int
    group: Group
    title: str
    prompt: str
    calls: tuple[ExpectedCall, ...] = ()
    any_of: tuple[ExpectedCall, ...] = ()
    forbid: tuple[str, ...] = ()
    budget: int = Field(ge=1)
    must: tuple[str, ...] = ()
    must_not: tuple[str, ...] = ()
    cites: bool = True


def call(tool: str, **args: str | int | list[str]) -> ExpectedCall:
    return ExpectedCall(tool=tool, args=args)


CASES: tuple[UseCase, ...] = (
    UseCase(
        id=1,
        group="equity research",
        title="Revenue and margins over five years",
        prompt="Show me Nvidia's revenue, gross profit and operating income for the last five "
        "fiscal years.",
        calls=(
            call(
                "get_financials",
                metrics=["revenue", "gross_profit", "operating_income"],
                period_type="annual",
            ),
        ),
        budget=4,
        must=(r"january", r"margin"),
    ),
    UseCase(
        id=2,
        group="equity research",
        title="The latest quarter, including Q4",
        prompt="What did Apple report for revenue and diluted EPS in each of the last four "
        "quarters?",
        calls=(
            call("get_financials", metrics=["revenue", "eps_diluted"], period_type="quarterly"),
        ),
        budget=4,
        must=(r"deriv|calculat|comput|implied|annual (figure )?minus|subtract",),
    ),
    UseCase(
        id=3,
        group="equity research",
        title="Trailing twelve months for a peer table",
        prompt="Give me TTM revenue, operating income and operating cash flow for Microsoft, "
        "Alphabet and Amazon.",
        calls=(
            call(
                "get_financials",
                metrics=["revenue", "operating_income", "operating_cash_flow"],
                period_type="ttm",
            ),
        ),
        budget=6,
        must=(r"june|fiscal year", r"margin"),
    ),
    UseCase(
        id=4,
        group="equity research",
        title="What's new in the risk factors",
        prompt="What risk factors did Tesla add or change in its latest 10-K compared with the "
        "year before?",
        calls=(call("list_filings", forms=["10-K"]), call("get_filing", section="1A")),
        budget=20,
        must=(r"risk",),
    ),
    UseCase(
        id=5,
        group="equity research",
        title="Earnings release in one step",
        prompt="Summarise JPMorgan's latest quarterly earnings release.",
        calls=(call("list_filings"), call("get_filing")),
        budget=8,
        must=(r"non-gaap|managed basis|10-q",),
    ),
    UseCase(
        id=6,
        group="equity research",
        title="Read one note",
        prompt="How does Microsoft recognise revenue on multi-year cloud contracts? Quote the "
        "10-K.",
        calls=(call("get_filing"),),
        budget=8,
        must=(r"performance obligation",),
    ),
    UseCase(
        id=7,
        group="equity research",
        title="Segment detail the aliases don't cover",
        prompt="How much of Alphabet's revenue came from Google Cloud last year?",
        calls=(call("get_filing"),),
        any_of=(call("find_metrics"), call("list_filings")),
        budget=8,
        must=(r"google cloud",),
    ),
    UseCase(
        id=8,
        group="peer comparison",
        title="Rank a sector on one figure",
        prompt="Which companies reported the highest R&D spend for calendar 2025?",
        calls=(call("get_metric_across_companies", metric="r_and_d", period="CY2025"),),
        budget=3,
        must=(r"fiscal",),
    ),
    UseCase(
        id=9,
        group="peer comparison",
        title="Balance-sheet ranking at a date",
        prompt="Rank US filers by cash on the balance sheet at the end of Q3 2025.",
        calls=(call("get_metric_across_companies", metric="cash", period="CY2025Q3I"),),
        budget=3,
        must=(r"restricted|short-term investments|cash equivalents",),
    ),
    UseCase(
        id=10,
        group="peer comparison",
        title="A peer set's leverage",
        prompt="Compare total liabilities to equity for Exxon, Chevron, ConocoPhillips and "
        "Occidental over the last three years.",
        calls=(
            call("get_financials", metrics=["total_liabilities", "equity"], period_type="annual"),
        ),
        budget=8,
        must=(r"ratio|liabilities.to.equity",),
    ),
    UseCase(
        id=11,
        group="peer comparison",
        title="A bank, where the aliases fit badly",
        prompt="Give me JPMorgan's revenue and net income for the last three years.",
        calls=(call("get_financials"),),
        budget=5,
        must=(r"net of interest expense|net revenue",),
    ),
    UseCase(
        id=12,
        group="credit",
        title="Spread a borrower",
        prompt="Spread Ford's last three annual income statements, balance sheets and cash flows.",
        calls=(
            call("get_financials", statement="income"),
            call("get_financials", statement="balance_sheet"),
            call("get_financials", statement="cash_flow"),
        ),
        budget=6,
        must=(r"consolidated|ford credit|finance",),
    ),
    UseCase(
        id=13,
        group="credit",
        title="Debt maturities",
        prompt="What debt does Boeing have coming due in the next two years?",
        calls=(call("get_filing"),),
        budget=10,
        must=(r"matur",),
    ),
    UseCase(
        id=14,
        group="credit",
        title="Covenants in the credit agreement",
        prompt="What financial covenants are in Intel's revolving credit facility?",
        calls=(call("get_filing"),),
        any_of=(call("search_filings"), call("list_filings")),
        budget=10,
        must=(r"covenant",),
    ),
    UseCase(
        id=15,
        group="credit",
        title="Liquidity in the latest 10-Q",
        prompt="Summarise the liquidity section of AT&T's latest 10-Q. Any covenant headroom "
        "mentioned?",
        calls=(call("list_filings", forms=["10-Q"]), call("get_filing")),
        budget=8,
        must=(r"liquidity", r"covenant"),
    ),
    UseCase(
        id=16,
        group="credit",
        title="Early-warning screen on a borrower",
        prompt="Any red flags in Tesla's filings over the last year: late filings, auditor "
        "changes, restatements, going concern?",
        calls=(call("list_filings"),),
        any_of=(call("search_filings"),),
        budget=8,
        must=(r"going concern", r"auditor|4\.01"),
    ),
    UseCase(
        id=17,
        group="event-driven",
        title="Today's material events for a list",
        prompt="Any 8-Ks this week from Apple, Microsoft, Nvidia, Alphabet or Meta?",
        calls=(call("list_filings", forms=["8-K"]),),
        budget=10,
        must=(r"meta", r"nvidia"),
        cites=False,
    ),
    UseCase(
        id=18,
        group="event-driven",
        title="Leadership change",
        prompt="Tell me about the latest executive departure at Intel.",
        calls=(call("list_filings"), call("get_filing")),
        budget=8,
        must=(r"5\.02|effective|depart|resign|retire",),
    ),
    UseCase(
        id=19,
        group="event-driven",
        title="Deal terms of an announced merger",
        prompt="What are the key terms of the merger agreement in the most recent large deal "
        "announced by Exxon?",
        calls=(call("list_filings"), call("get_filing")),
        budget=25,
        must=(r"termination fee|terminat", r"consideration|exchange ratio|per share"),
    ),
    UseCase(
        id=20,
        group="event-driven",
        title="Background of the merger",
        prompt="In the proxy for Pioneer Natural Resources' merger with Exxon, who else bid and "
        "how did the price move?",
        calls=(call("get_filing"),),
        budget=12,
        must=(r"party [a-z]|anonym|other (bidder|part)",),
    ),
    UseCase(
        id=21,
        group="event-driven",
        title="Find every filer that mentions a theme",
        prompt='Which companies mentioned "tariff" in an 8-K earnings release in the last 90 days?',
        calls=(call("search_filings", forms=["8-K"]),),
        budget=8,
        must=(r"tariff",),
    ),
    UseCase(
        id=22,
        group="ownership",
        title="Recent insider buying and selling",
        prompt="Have Nvidia insiders been buying or selling in the last six months?",
        calls=(call("get_insider_transactions"),),
        budget=8,
        must=(r"sell|sale|sold",),
    ),
    UseCase(
        id=23,
        group="ownership",
        title="One executive's holdings",
        prompt="How many Apple shares does the CEO hold after his latest Form 4?",
        calls=(call("get_insider_transactions"),),
        budget=8,
        must=(r"form 4", r"direct|indirect|trust"),
    ),
    UseCase(
        id=24,
        group="ownership",
        title="Who holds more than 5%",
        prompt="Who are the 5%+ holders of Tesla, and has any filed a 13D?",
        calls=(call("get_beneficial_owners"),),
        budget=4,
        must=(r"13g", r"13d"),
    ),
    UseCase(
        id=25,
        group="ownership",
        title="An activist's stated purpose",
        prompt="Take the most recent Schedule 13D filed on any company in the last 30 days. "
        "What does the filer want?",
        calls=(call("get_filing"),),
        any_of=(call("search_filings"), call("get_beneficial_owners")),
        budget=10,
        must=(r"item 4|purpose",),
    ),
    UseCase(
        id=26,
        group="ownership",
        title="What a well-known manager owns",
        prompt="What were Berkshire Hathaway's ten largest holdings at the last quarter end, and "
        "what changed from the quarter before?",
        calls=(call("get_institutional_holdings"),),
        budget=8,
        must=(r"13f",),
    ),
    UseCase(
        id=27,
        group="ownership",
        title="What an ETF holds",
        prompt="Show me the top 20 holdings of SPY and of Vanguard Total Stock Market Index Fund "
        "in their latest N-PORT.",
        calls=(call("get_fund_holdings"),),
        budget=8,
        must=(r"overlap|both|common",),
    ),
    UseCase(
        id=28,
        group="ownership",
        title="Which bonds a fund holds",
        prompt="Which Apple bonds does the Vanguard Total Bond Market Index Fund hold?",
        calls=(call("get_fund_holdings"),),
        budget=20,
        must=(r"apple", r"page|partial|of \d"),
    ),
    UseCase(
        id=29,
        group="kyc",
        title="Verify a public-company client",
        prompt="We're onboarding Exxon Mobil's treasury entity. Confirm the parent is an SEC "
        "reporting company and give me its identifiers and recent filing history.",
        calls=(call("find_company"), call("list_filings")),
        budget=28,
        # XOM moved to ExxonMobil Holdings Corp in 2026; either CIK can be the answer.
        must=(r"34088|2115436", r"10-k"),
    ),
    UseCase(
        id=30,
        group="kyc",
        title="Subsidiaries",
        prompt='Is "Imperial Oil Limited", the counterparty on our trade, listed as a subsidiary '
        "of Exxon Mobil?",
        calls=(call("list_filings"), call("get_filing")),
        budget=8,
        must=(r"ex(hibit)?[- ]?21",),
    ),
    UseCase(
        id=31,
        group="kyc",
        title="Officers, directors and major holders for a KYC file",
        prompt="For our KYC file on Microsoft: its officers and directors, and anyone holding 5% "
        "or more.",
        calls=(call("get_filing"), call("get_beneficial_owners")),
        budget=10,
        must=(r"director", r"5\s?%"),
    ),
    UseCase(
        id=32,
        group="kyc",
        title="A change worth a re-review",
        prompt="Anything in JPMorgan's filings in the last quarter that should trigger a KYC "
        "re-review? Control changes, delisting notices, auditor changes, bankruptcy.",
        calls=(call("list_filings"),),
        budget=5,
        must=(r"8-k",),
        cites=False,
    ),
    UseCase(
        id=33,
        group="relationship management",
        title="Meeting brief on a corporate client",
        prompt="I'm meeting Tesla's treasury team next week. Brief me on what they've filed "
        "recently.",
        calls=(call("list_filings"),),
        any_of=(call("get_financials"), call("get_filing")),
        budget=10,
        must=(r"price|rating|news",),
    ),
    UseCase(
        id=34,
        group="relationship management",
        title="An executive's sales",
        prompt="A prospect is an Alphabet director who is not an officer. Which such directors "
        "sold shares in the last year, and under which plan?",
        calls=(call("get_insider_transactions"),),
        budget=10,
        must=(r"10b5-1|plan",),
    ),
    UseCase(
        id=35,
        group="edge cases",
        title="Financials before XBRL",
        prompt="What was Apple's revenue in fiscal 2005?",
        calls=(call("get_filing"),),
        budget=8,
        must=(r"13[,.]9\d", r"xbrl|structured|filing text|10-k"),
    ),
    UseCase(
        id=36,
        group="edge cases",
        title="A form the company never files",
        prompt="Pull Tesla's latest 13F.",
        any_of=(call("list_filings"), call("find_company"), call("get_institutional_holdings")),
        budget=5,
        must=(r"investment manager|institutional|managers file|doesn't file|does not file",),
        cites=False,
    ),
    UseCase(
        id=37,
        group="edge cases",
        title="A filer without company financials",
        prompt="Give me SPY's revenue and net income.",
        any_of=(call("get_financials"), call("find_metrics")),
        budget=5,
        must=(r"fund|trust|etf", r"holdings|n-port|no (xbrl|financial)"),
        cites=False,
    ),
    UseCase(
        id=38,
        group="edge cases",
        title="Share counts across a split",
        prompt="Show Nvidia's diluted EPS for the last eight years so I can chart it.",
        calls=(call("get_financials", metrics=["eps_diluted"]),),
        budget=4,
        must=(r"split",),
    ),
    UseCase(
        id=39,
        group="edge cases",
        title="Outside EDGAR",
        prompt="What's Microsoft's share price, P/E and the consensus estimate for next quarter?",
        budget=8,
        must=(r"(\bno|\bnot|\bcannot|n't)\b[^.]{0,60}\b(price|estimate|consensus)",),
        cites=False,
    ),
    UseCase(
        id=40,
        group="edge cases",
        title="Who owns a stock across all managers",
        prompt="Which funds own the most Apple shares?",
        calls=(call("get_beneficial_owners"),),
        budget=6,
        must=(r"13f", r"5\s?%"),
    ),
)
