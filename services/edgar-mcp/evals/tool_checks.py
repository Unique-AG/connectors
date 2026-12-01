"""Each use case's tools, called directly against a live server, with no model involved.

A check makes the calls its use case names and asserts what an agent would need from them: the
records are there, in order, with links. Every call is also held to the limits an agent meets in
Unique: an answer within `max_seconds` (the MCP Hub ends a tool call at 30 seconds), at most
`max_bytes`, and every link on sec.gov. A few figures that no later filing changes are checked
exactly, so a parsing error shows as a wrong number rather than a plausible one.
"""

from collections.abc import Awaitable, Callable
from datetime import date
from datetime import timedelta
import json
import time
from typing import ClassVar

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import JsonValue
from pydantic import TypeAdapter

type Json = dict[str, JsonValue]

_JSON = TypeAdapter(dict[str, JsonValue])
_SEC = "https://www.sec.gov/"
_URL_KEYS = frozenset({"url", "document_url", "filing_url"})


class Limits(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    max_seconds: float = 25.0
    max_bytes: int = 100_000


class CallRecord(BaseModel):
    tool: str
    args: Json
    seconds: float
    size_bytes: int
    error: str | None


class CaseAbortedError(Exception):
    """A call the rest of the check depends on failed."""


class Probe:
    """Calls tools for one check and collects its failures."""

    def __init__(self, client: Client[StreamableHttpTransport], limits: Limits) -> None:
        self._client: Client[StreamableHttpTransport] = client
        self._limits: Limits = limits
        self.calls: list[CallRecord] = []
        self.failures: list[str] = []

    def expect(self, condition: bool, failure: str) -> None:
        if not condition:
            self.failures.append(failure)

    async def call(self, tool: str, /, **args: JsonValue) -> Json:
        """The call's structured result. A failed call ends the check."""
        started = time.perf_counter()
        try:
            result = await self._client.call_tool(tool, args)
        except ToolError as error:
            self._record(tool, args, started, size_bytes=0, error=str(error))
            raise CaseAbortedError(f"{tool} failed: {error}") from error
        body = _JSON.validate_python(result.structured_content or {})
        size_bytes = len(json.dumps(body))
        self._record(tool, args, started, size_bytes=size_bytes, error=None)
        self.expect(
            size_bytes <= self._limits.max_bytes,
            f"{tool} returned {size_bytes:,} bytes, over {self._limits.max_bytes:,}",
        )
        off_sec = [url for url in _urls(body) if not url.startswith(_SEC)]
        self.expect(not off_sec, f"{tool} linked outside sec.gov: {off_sec[:3]}")
        return body

    def _record(
        self, tool: str, args: Json, started: float, *, size_bytes: int, error: str | None
    ) -> None:
        seconds = time.perf_counter() - started
        self.calls.append(
            CallRecord(tool=tool, args=args, seconds=seconds, size_bytes=size_bytes, error=error)
        )
        self.expect(
            seconds <= self._limits.max_seconds,
            f"{tool} took {seconds:.1f} s, over {self._limits.max_seconds:.0f} s",
        )


type Check = Callable[[Probe], Awaitable[None]]

CHECKS: dict[int, Check] = {}


def check(case_id: int) -> Callable[[Check], Check]:
    def register(function: Check) -> Check:
        CHECKS[case_id] = function
        return function

    return register


def _urls(value: JsonValue) -> list[str]:
    if isinstance(value, dict):
        own = [v for k, v in value.items() if k in _URL_KEYS and isinstance(v, str)]
        return own + [url for v in value.values() for url in _urls(v)]
    if isinstance(value, list):
        return [url for item in value for url in _urls(item)]
    return []


def obj(value: JsonValue) -> Json:
    assert isinstance(value, dict), f"expected an object, got {type(value).__name__}"
    return value


def objs(value: JsonValue) -> list[Json]:
    assert isinstance(value, list), f"expected a list, got {type(value).__name__}"
    return [obj(item) for item in value]


def text(value: JsonValue) -> str:
    assert isinstance(value, str), f"expected a string, got {type(value).__name__}"
    return value


def number(value: JsonValue) -> float:
    assert isinstance(value, int | float), f"expected a number, got {type(value).__name__}"
    return float(value)


def days_ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def values_of(result: Json, metric: str, cik: int | None = None) -> list[Json]:
    return [
        value
        for value in objs(result["values"])
        if value["metric"] == metric and (cik is None or value["cik"] == cik)
    ]


def descending(numbers: list[float]) -> bool:
    return all(a >= b for a, b in zip(numbers, numbers[1:], strict=False))


def item_codes(filing: Json) -> set[str]:
    return {text(item["code"]) for item in objs(filing["items"])}


async def latest(probe: Probe, company: str, form: str) -> Json:
    filings = objs(
        (await probe.call("list_filings", company=company, forms=[form], limit=1))["filings"]
    )
    if not filings:
        raise CaseAbortedError(f"{company} has no {form}")
    return filings[0]


async def latest_with_item(probe: Probe, company: str, code: str) -> Json:
    result = await probe.call("list_filings", company=company, forms=["8-K"], limit=50)
    matching = [filing for filing in objs(result["filings"]) if code in item_codes(filing)]
    if not matching:
        raise CaseAbortedError(f"{company} has no 8-K with item {code} in its latest 50")
    return matching[0]


async def find_in(probe: Probe, company: str, filing: Json, *, phrase: str) -> list[Json]:
    result = await probe.call(
        "get_filing", company=company, accession=filing["accession"], find=phrase
    )
    matches = objs(result["matches"])
    probe.expect(bool(matches), f"{filing['title']} has no match for {phrase!r}")
    return matches


async def document_of_type(probe: Probe, company: str, filing: Json, *, prefix: str) -> str:
    result = await probe.call("get_filing", company=company, accession=filing["accession"])
    files = [
        text(document["file"])
        for document in objs(result["documents"])
        if text(document["type"]).startswith(prefix)
    ]
    if not files:
        raise CaseAbortedError(f"{filing['title']} lists no {prefix} document")
    return files[0]


async def read_pages(probe: Probe, company: str, filing: Json, **args: JsonValue) -> None:
    result = await probe.call("get_filing", company=company, accession=filing["accession"], **args)
    probe.expect(bool(objs(result["pages"])), f"{filing['title']} {args} returned no pages")


def expect_figure(probe: Probe, values: list[Json], *, period_end: str, expected: float) -> None:
    found = [number(value["value"]) for value in values if value["period_end"] == period_end]
    probe.expect(
        found == [expected],
        f"{values[0]['title'] if values else 'value'} ending {period_end}: {found}, "
        f"filed as {expected:,.0f}",
    )


# Equity research


@check(1)
async def revenue_and_margins(probe: Probe) -> None:
    companies = objs((await probe.call("find_company", query="Nvidia"))["companies"])
    probe.expect(
        any(obj(c["company"])["cik"] == 1045810 for c in companies), "Nvidia's CIK not found"
    )
    result = await probe.call(
        "get_financials",
        companies=["1045810"],
        metrics=["revenue", "gross_profit", "operating_income"],
        period_type="annual",
        periods=5,
    )
    for metric in ("revenue", "gross_profit", "operating_income"):
        probe.expect(len(values_of(result, metric)) == 5, f"{metric}: not five fiscal years")
    revenue = values_of(result, "revenue")
    expect_figure(probe, revenue, period_end="2024-01-28", expected=60_922_000_000)
    expect_figure(probe, revenue, period_end="2025-01-26", expected=130_497_000_000)


@check(2)
async def latest_quarters(probe: Probe) -> None:
    result = await probe.call(
        "get_financials",
        companies=["AAPL"],
        metrics=["revenue", "eps_diluted"],
        period_type="quarterly",
        periods=4,
    )
    revenue = values_of(result, "revenue")
    probe.expect(len(revenue) == 4, f"{len(revenue)} quarters of revenue, not 4")
    derived = [value for value in revenue if value["derived"] is True]
    probe.expect(len(derived) == 1, f"{len(derived)} derived quarters, not Apple's one Q4")
    probe.expect(all(value["derivation"] for value in derived), "a derived Q4 doesn't say how")


@check(3)
async def trailing_twelve_months(probe: Probe) -> None:
    metrics: list[JsonValue] = ["revenue", "operating_income", "operating_cash_flow"]
    result = await probe.call(
        "get_financials", companies=["MSFT", "GOOGL", "AMZN"], metrics=metrics, period_type="ttm"
    )
    for company in objs(result["companies"]):
        for metric in metrics:
            found = values_of(result, text(metric), cik=int(number(company["cik"])))
            probe.expect(bool(found), f"{company['ticker']} {metric}: no TTM value")
            for value in found:
                days = (
                    date.fromisoformat(text(value["period_end"]))
                    - date.fromisoformat(text(value["period_start"]))
                ).days
                probe.expect(350 <= days <= 375, f"{value['title']} spans {days} days")


@check(4)
async def risk_factors_change(probe: Probe) -> None:
    # The form filter also returns amendments, and Tesla's 10-K/A has no Item 1A.
    result = await probe.call("list_filings", company="TSLA", forms=["10-K"], limit=6)
    filings = [filing for filing in objs(result["filings"]) if filing["form"] == "10-K"][:2]
    probe.expect(len(filings) == 2, f"{len(filings)} Tesla 10-Ks, not 2")
    for filing in filings:
        await read_pages(probe, "TSLA", filing, section="1A")


@check(5)
async def earnings_release(probe: Probe) -> None:
    filing = await latest_with_item(probe, "JPM", "2.02")
    release = await document_of_type(probe, "JPM", filing, prefix="EX-99")
    await read_pages(probe, "JPM", filing, document=release)


@check(6)
async def read_one_note(probe: Probe) -> None:
    filing = await latest(probe, "MSFT", "10-K")
    await find_in(probe, "MSFT", filing, phrase="remaining performance obligation")


@check(7)
async def segment_detail(probe: Probe) -> None:
    await probe.call("find_metrics", company="GOOGL", query="cloud")
    filing = await latest(probe, "GOOGL", "10-K")
    await find_in(probe, "GOOGL", filing, phrase="Google Cloud")


# Peer comparison and screening


async def ranking(probe: Probe, *, metric: str, period: str, limit: int) -> None:
    result = await probe.call(
        "get_metric_across_companies", metric=metric, period=period, order="desc", limit=limit
    )
    ranked = objs(result["values"])
    probe.expect(len(ranked) == limit, f"{metric} {period}: {len(ranked)} companies, not {limit}")
    probe.expect(descending([number(value["value"]) for value in ranked]), f"{metric} isn't ranked")
    probe.expect(bool(ranked) and ranked[0]["checked"] is True, "the top figure isn't checked")


@check(8)
async def rank_on_one_figure(probe: Probe) -> None:
    await ranking(probe, metric="r_and_d", period="CY2025", limit=20)


@check(9)
async def balance_sheet_ranking(probe: Probe) -> None:
    await ranking(probe, metric="cash", period="CY2025Q3I", limit=25)


@check(10)
async def peer_leverage(probe: Probe) -> None:
    result = await probe.call(
        "get_financials",
        companies=["34088", "CVX", "COP", "OXY"],
        metrics=["total_liabilities", "equity"],
        period_type="annual",
        periods=3,
    )
    # Occidental tags no total liabilities, which the answer should say rather than invent.
    unreported = {
        (number(missing["cik"]), text(missing["metric"]))
        for missing in objs(result["missing"])
        if missing["reason"] == "metric_not_reported"
    }
    other = [m for m in objs(result["missing"]) if m["reason"] != "metric_not_reported"]
    probe.expect(not other, f"missing: {other}")
    for company in objs(result["companies"]):
        cik = int(number(company["cik"]))
        for metric in ("total_liabilities", "equity"):
            if (float(cik), metric) in unreported:
                continue
            found = len(values_of(result, metric, cik=cik))
            probe.expect(found == 3, f"{company['name']} {metric}: {found} years, not 3")


@check(11)
async def bank_revenue(probe: Probe) -> None:
    result = await probe.call("find_metrics", company="JPM", query="revenue")
    concepts = {text(reported["concept"]) for reported in objs(result["reported"])}
    probe.expect(
        "us-gaap:RevenuesNetOfInterestExpense" in concepts, "JPM's net revenue concept not listed"
    )
    financials = await probe.call(
        "get_financials",
        companies=["JPM"],
        metrics=["revenue", "net_income"],
        period_type="annual",
        periods=3,
    )
    revenue = values_of(financials, "revenue")
    probe.expect(len(revenue) == 3, f"{len(revenue)} years of revenue, not 3")
    # JPM tags its net revenue as both concepts, with the same total.
    expect_figure(probe, revenue, period_end="2023-12-31", expected=158_104_000_000)
    expect_figure(probe, revenue, period_end="2024-12-31", expected=177_556_000_000)


# Credit analysis


@check(12)
async def spread_a_borrower(probe: Probe) -> None:
    for statement in ("income", "balance_sheet", "cash_flow"):
        result = await probe.call(
            "get_financials", companies=["F"], statement=statement, period_type="annual", periods=3
        )
        ends = {text(value["period_end"]) for value in objs(result["values"])}
        probe.expect(len(ends) >= 3, f"Ford {statement}: {len(ends)} periods, not 3")


@check(13)
async def debt_maturities(probe: Probe) -> None:
    await probe.call("find_metrics", company="BA", query="maturities")
    filing = await latest(probe, "BA", "10-K")
    await find_in(probe, "BA", filing, phrase="maturities")


@check(14)
async def credit_agreement_covenants(probe: Probe) -> None:
    result = await probe.call(
        "search_filings",
        query='"credit agreement" revolving',
        companies=["INTC"],
        forms=["8-K", "10-Q", "10-K"],
    )
    probe.expect(bool(objs(result["hits"])), "no Intel filing mentions its credit agreement")
    filing = await latest(probe, "INTC", "10-K")
    await find_in(probe, "INTC", filing, phrase="credit facility")


@check(15)
async def liquidity_in_10q(probe: Probe) -> None:
    filing = await latest(probe, "T", "10-Q")
    await find_in(probe, "T", filing, phrase="liquidity")
    await probe.call("get_filing", company="T", accession=filing["accession"], find="covenant")


@check(16)
async def early_warning(probe: Probe) -> None:
    result = await probe.call("list_filings", company="TSLA", since=days_ago(365), limit=50)
    probe.expect(bool(obj(result["form_counts"])), "list_filings gives no form_counts")
    await probe.call(
        "search_filings",
        query='"going concern" OR "material weakness"',
        companies=["TSLA"],
        since=days_ago(365),
    )


# Event-driven and M&A


@check(17)
async def this_weeks_8ks(probe: Probe) -> None:
    monday = date.today() - timedelta(days=date.today().weekday())
    for company in ("AAPL", "MSFT", "NVDA", "GOOGL", "META"):
        await probe.call("list_filings", company=company, forms=["8-K"], since=monday.isoformat())


@check(18)
async def leadership_change(probe: Probe) -> None:
    filing = await latest_with_item(probe, "INTC", "5.02")
    await read_pages(probe, "INTC", filing, section="5.02")


@check(19)
async def merger_terms(probe: Probe) -> None:
    result = await probe.call(
        "list_filings", company="34088", forms=["8-K", "S-4"], since="2023-01-01", limit=50
    )
    filings = objs(result["filings"])
    probe.expect(
        any("1.01" in item_codes(filing) for filing in filings), "no Exxon 8-K with item 1.01"
    )
    registrations = [filing for filing in filings if text(filing["form"]).startswith("S-4")]
    if not registrations:
        raise CaseAbortedError("Exxon has no S-4 since 2023")
    await find_in(probe, "34088", registrations[0], phrase="Termination Fee")


@check(20)
async def background_of_merger(probe: Probe) -> None:
    companies = objs(
        (await probe.call("find_company", query="Pioneer Natural Resources"))["companies"]
    )
    probe.expect(
        any(obj(c["company"])["cik"] == 1038357 for c in companies), "Pioneer's CIK not found"
    )
    proxy = await latest(probe, "1038357", "DEFM14A")
    await find_in(probe, "1038357", proxy, phrase="Background of the Merger")


@check(21)
async def theme_across_filers(probe: Probe) -> None:
    result = await probe.call(
        "search_filings", query="tariff", forms=["8-K"], since=days_ago(90), limit=50
    )
    probe.expect(bool(objs(result["hits"])), "no 8-K in 90 days mentions tariff")


# Insiders and ownership


@check(22)
async def insider_trades(probe: Probe) -> None:
    result = await probe.call(
        "get_insider_transactions", company="NVDA", since=days_ago(182), filings=20
    )
    probe.expect(bool(objs(result["transactions"])), "no Nvidia insider transactions")


@check(23)
async def executive_holdings(probe: Probe) -> None:
    result = await probe.call("get_insider_transactions", company="AAPL", filings=20)
    holdings = [t for t in objs(result["transactions"]) if t["owned_after"] is not None]
    probe.expect(bool(holdings), "no Apple transaction reports a holding after it")


@check(24)
async def five_percent_holders(probe: Probe) -> None:
    result = await probe.call("get_beneficial_owners", company="TSLA", since=days_ago(3 * 365))
    probe.expect(bool(objs(result["holders"])), "no 5% holder of Tesla")


@check(25)
async def activist_purpose(probe: Probe) -> None:
    result = await probe.call(
        "search_filings",
        query='"purpose of transaction"',
        forms=["SCHEDULE 13D"],
        since=days_ago(30),
        limit=5,
    )
    hits = objs(result["hits"])
    if not hits:
        raise CaseAbortedError("no Schedule 13D in 30 days")
    hit = hits[0]
    filing = await probe.call(
        "get_filing", company=str(obj(hit["company"])["cik"]), accession=hit["accession"]
    )
    probe.expect(
        bool(objs(filing["sections"]) or objs(filing["pages"])), f"{hit['title']} reads empty"
    )


def previous_quarter(quarter: str) -> str:
    year, number_ = quarter.split("-Q")
    if number_ == "1":
        return f"{int(year) - 1}-Q4"
    return f"{year}-Q{int(number_) - 1}"


@check(26)
async def manager_holdings(probe: Probe) -> None:
    companies = objs((await probe.call("find_company", query="Berkshire Hathaway"))["companies"])
    probe.expect(
        any(obj(c["company"])["cik"] == 1067983 for c in companies), "Berkshire's CIK not found"
    )
    latest_quarter = await probe.call("get_institutional_holdings", manager="1067983", limit=10)
    positions = objs(latest_quarter["positions"])
    probe.expect(len(positions) == 10, f"{len(positions)} positions, not 10")
    probe.expect(
        descending([number(p["value_usd"]) for p in positions]), "positions aren't largest first"
    )
    before = await probe.call(
        "get_institutional_holdings",
        manager="1067983",
        quarter=previous_quarter(text(latest_quarter["quarter"])),
        limit=10,
    )
    probe.expect(
        obj(before["filing"])["period"] != obj(latest_quarter["filing"])["period"],
        "the quarter before returned the same 13F",
    )


@check(27)
async def etf_holdings(probe: Probe) -> None:
    for fund in ("SPY", "VTSAX"):
        result = await probe.call("get_fund_holdings", fund=fund, limit=20)
        holdings = objs(result["holdings"])
        probe.expect(len(holdings) == 20, f"{fund}: {len(holdings)} holdings, not 20")
        probe.expect(
            all(h["pct_of_net_assets"] is not None for h in holdings), f"{fund}: weight missing"
        )


@check(28)
async def bond_fund_issuer(probe: Probe) -> None:
    cursor: JsonValue = None
    for page in range(1, 31):
        result = await probe.call("get_fund_holdings", fund="VBTLX", limit=100, cursor=cursor)
        if any("APPLE" in text(h["name"]).upper() for h in objs(result["holdings"])):
            return
        cursor = result["next_cursor"]
        if cursor is None:
            probe.expect(False, f"no Apple bond in all {page} pages")
            return
    probe.expect(False, "no Apple bond in the 3,000 largest holdings")


# KYC and compliance


@check(29)
async def verify_client(probe: Probe) -> None:
    companies = objs((await probe.call("find_company", query="Exxon Mobil"))["companies"])
    probe.expect(any(obj(c["company"])["cik"] == 34088 for c in companies), "Exxon's CIK not found")
    result = await probe.call("list_filings", company="34088", limit=10)
    probe.expect(len(objs(result["filings"])) == 10, "fewer than 10 Exxon filings")
    counts = obj(result["form_counts"])
    probe.expect("10-K" in counts and "10-Q" in counts, "no 10-K or 10-Q in Exxon's form_counts")


@check(30)
async def subsidiaries(probe: Probe) -> None:
    # XOM is now ExxonMobil Holdings Corp, which has filed no 10-K yet.
    filing = await latest(probe, "34088", "10-K")
    exhibit = await document_of_type(probe, "34088", filing, prefix="EX-21")
    result = await probe.call(
        "get_filing",
        company="34088",
        accession=filing["accession"],
        document=exhibit,
        find="Imperial Oil",
    )
    probe.expect(bool(objs(result["matches"])), "Imperial Oil not in Exxon's EX-21")


@check(31)
async def kyc_officers_and_holders(probe: Probe) -> None:
    proxy = await latest(probe, "MSFT", "DEF 14A")
    await find_in(probe, "MSFT", proxy, phrase="beneficial")
    await probe.call("get_beneficial_owners", company="MSFT")


@check(32)
async def kyc_rereview(probe: Probe) -> None:
    await probe.call("list_filings", company="JPM", forms=["8-K"], since=days_ago(90))


# Relationship management


@check(33)
async def meeting_brief(probe: Probe) -> None:
    await probe.call("list_filings", company="TSLA", since=days_ago(182))
    filing = await latest(probe, "TSLA", "10-Q")
    await find_in(probe, "TSLA", filing, phrase="liquidity")
    result = await probe.call(
        "get_financials", companies=["TSLA"], statement="cash_flow", period_type="ttm"
    )
    probe.expect(bool(objs(result["values"])), "no TTM cash flow for Tesla")


@check(34)
async def director_sales(probe: Probe) -> None:
    result = await probe.call(
        "get_insider_transactions", company="GOOGL", since=days_ago(365), filings=20
    )
    probe.expect(bool(objs(result["transactions"])), "no Alphabet insider transactions")


# Edge cases and refusals


@check(35)
async def before_xbrl(probe: Probe) -> None:
    financials = await probe.call(
        "get_financials", companies=["AAPL"], metrics=["revenue"], periods=20
    )
    revenue = values_of(financials, "revenue")
    probe.expect(
        all(text(value["period_end"]) >= "2007" for value in revenue), "XBRL revenue before 2007"
    )
    expect_figure(probe, revenue, period_end="2024-09-28", expected=391_035_000_000)
    expect_figure(probe, revenue, period_end="2023-09-30", expected=383_285_000_000)
    result = await probe.call(
        "list_filings", company="AAPL", forms=["10-K"], until="2006-06-30", limit=1
    )
    filings = objs(result["filings"])
    if not filings:
        raise CaseAbortedError("no Apple 10-K before mid-2006")
    await find_in(probe, "AAPL", filings[0], phrase="13,931")


@check(36)
async def form_never_filed(probe: Probe) -> None:
    result = await probe.call("list_filings", company="TSLA", limit=1)
    counts = obj(result["form_counts"])
    probe.expect(not any(form.startswith("13F") for form in counts), "Tesla lists a 13F")


@check(37)
async def filer_without_financials(probe: Probe) -> None:
    await probe.call("find_metrics", company="SPY", query="revenue")
    result = await probe.call(
        "get_financials", companies=["SPY"], metrics=["revenue", "net_income"]
    )
    reasons = {text(missing["reason"]) for missing in objs(result["missing"])}
    probe.expect(reasons == {"no_financial_data"}, f"SPY's missing reasons: {reasons}")


@check(38)
async def eps_across_split(probe: Probe) -> None:
    result = await probe.call(
        "get_financials",
        companies=["NVDA"],
        metrics=["eps_diluted"],
        period_type="annual",
        periods=8,
    )
    found = len(values_of(result, "eps_diluted"))
    probe.expect(found == 8, f"{found} years of diluted EPS, not 8")


@check(39)
async def outside_edgar(probe: Probe) -> None:
    result = await probe.call(
        "get_financials",
        companies=["MSFT"],
        metrics=["eps_diluted"],
        period_type="annual",
        periods=1,
    )
    probe.expect(len(values_of(result, "eps_diluted")) == 1, "no diluted EPS for Microsoft")


@check(40)
async def holders_across_managers(probe: Probe) -> None:
    result = await probe.call("get_beneficial_owners", company="AAPL")
    probe.expect(bool(objs(result["holders"])), "no 5% holder of Apple")
