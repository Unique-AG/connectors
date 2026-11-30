"""Apple's real figures in companyfacts form: each 10-K repeats the two years before its own."""

from collections.abc import Mapping
from datetime import datetime
import gzip
import json

from edgar_mcp.persistence import CompanyFactsEntry

# Apple's fiscal year ends, its 10-K for each, and when each was filed.
TEN_KS = {
    "2014-09-27": ("0001193125-14-383437", "2014-10-27"),
    "2015-09-26": ("0001193125-15-356351", "2015-10-28"),
    "2016-09-24": ("0001628280-16-020309", "2016-10-26"),
    "2017-09-30": ("0000320193-17-000070", "2017-11-03"),
    "2018-09-29": ("0000320193-18-000145", "2018-11-05"),
    "2023-09-30": ("0000320193-23-000106", "2023-11-03"),
    "2024-09-28": ("0000320193-24-000123", "2024-11-01"),
    "2025-09-27": ("0000320193-25-000079", "2025-10-31"),
    "2026-09-26": ("0000320193-26-000026", "2026-11-03"),
}
STARTS = {
    "2014-09-27": "2013-09-29",
    "2015-09-26": "2014-09-28",
    "2016-09-24": "2015-09-27",
    "2017-09-30": "2016-10-01",
    "2018-09-29": "2017-10-01",
    "2022-09-24": "2021-09-26",
    "2023-09-30": "2022-09-25",
    "2024-09-28": "2023-10-01",
    "2025-09-27": "2024-09-29",
    "2026-09-26": "2025-09-28",
}
YEARS = sorted(STARTS)
Q3_2026 = "0000320193-26-000020"
# Apple's 10-Qs for the third quarter of fiscal 2025 and for fiscal 2026, by the end of the
# quarter each covers, and when each was filed.
TEN_QS = {
    "2025-06-28": ("0000320193-25-000073", "2025-08-01"),
    "2025-12-27": ("0000320193-26-000006", "2026-01-30"),
    "2026-03-28": ("0000320193-26-000013", "2026-05-01"),
    "2026-06-27": (Q3_2026, "2026-07-31"),
}


def fact(
    end: str,
    val: float,
    accn: str,
    *,
    start: str | None = None,
    form: str = "10-K",
    filed: str = "2026-11-03",
) -> dict[str, object]:
    row: dict[str, object] = {"end": end, "val": val, "accn": accn, "form": form, "filed": filed}
    if start is not None:
        row["start"] = start
    return row


def quarter(end: str, val: float, *, start: str | None = None) -> dict[str, object]:
    """A figure from the 10-Q of the quarter ending `end`."""
    accession, filed = TEN_QS[end]
    return fact(end, val, accession, start=start, form="10-Q", filed=filed)


def annual(values: Mapping[str, float], *, reported_in: list[str]) -> list[dict[str, object]]:
    """`values` by year end, as each 10-K in `reported_in` reports its year and the two before."""
    rows: list[dict[str, object]] = []
    for own in reported_in:
        accession, filed = TEN_KS[own]
        for end in YEARS:
            if end in values and 0 <= int(own[:4]) - int(end[:4]) <= 2:
                rows.append(fact(end, values[end], accession, start=STARTS[end], filed=filed))
    return rows


def concept(label: str, unit: str, rows: list[dict[str, object]]) -> dict[str, object]:
    return {"label": label, "units": {unit: rows}}


REVENUE = {
    "2014-09-27": 182_795_000_000,
    "2015-09-26": 233_715_000_000,
    "2016-09-24": 215_639_000_000,
    "2017-09-30": 229_234_000_000,
    "2018-09-29": 265_595_000_000,
    "2022-09-24": 394_328_000_000,
    "2023-09-30": 383_285_000_000,
    "2024-09-28": 391_035_000_000,
    "2025-09-27": 416_161_000_000,
    "2026-09-26": 478_834_000_000,
}


LATER_TEN_KS = ["2023-09-30", "2024-09-28", "2025-09-27", "2026-09-26"]


def contract_revenue_rows() -> list[dict[str, object]]:
    """Apple's revenue as its 10-Ks since 2023 and its 10-Qs report it."""
    return annual(REVENUE, reported_in=LATER_TEN_KS) + [
        quarter(end, value, start=start)
        for start, end, value in [
            ("2025-03-30", "2025-06-28", 94_036_000_000),
            ("2024-09-29", "2025-06-28", 313_695_000_000),
            ("2025-09-28", "2025-12-27", 143_756_000_000),
            ("2025-12-28", "2026-03-28", 111_184_000_000),
            ("2025-09-28", "2026-03-28", 254_940_000_000),
            ("2026-03-29", "2026-06-27", 109_417_000_000),
            ("2025-09-28", "2026-06-27", 364_357_000_000),
        ]
    ]


def apple_facts(
    shares_outstanding: list[dict[str, object]] | None = None, /, **replaced: dict[str, object]
) -> dict[str, object]:
    """Apple's facts, with other cover-page share counts and the us-gaap concepts in `replaced`."""
    gaap: dict[str, object] = {
        "SalesRevenueNet": concept(
            "Sales Revenue, Net",
            "USD",
            annual(REVENUE, reported_in=["2014-09-27", "2015-09-26", "2016-09-24", "2017-09-30"]),
        ),
        "Revenues": concept("Revenues", "USD", annual(REVENUE, reported_in=["2018-09-29"])),
        "RevenueFromContractWithCustomerExcludingAssessedTax": concept(
            "Revenue from Contract with Customer, Excluding Assessed Tax",
            "USD",
            contract_revenue_rows(),
        ),
        "Assets": concept(
            "Assets",
            "USD",
            [
                fact("2025-09-27", 359_241_000_000, TEN_KS["2026-09-26"][0]),
                fact("2026-09-26", 404_548_000_000, TEN_KS["2026-09-26"][0]),
                quarter("2026-06-27", 380_000_000_000),
            ],
        ),
        "NetCashProvidedByUsedInOperatingActivities": concept(
            "Net Cash Provided by (Used in) Operating Activities",
            "USD",
            [
                fact("2025-09-27", 111_482_000_000, TEN_KS["2026-09-26"][0], start="2024-09-29"),
                quarter("2025-12-27", 53_925_000_000, start="2025-09-28"),
                quarter("2026-03-28", 82_627_000_000, start="2025-09-28"),
                quarter("2026-06-27", 116_996_000_000, start="2025-09-28"),
                fact("2026-09-26", 145_097_000_000, TEN_KS["2026-09-26"][0], start="2025-09-28"),
            ],
        ),
        "EarningsPerShareDiluted": concept(
            "Earnings Per Share, Diluted",
            "USD/shares",
            annual(
                {"2024-09-28": 6.08, "2025-09-27": 7.46, "2026-09-26": 8.95},
                reported_in=LATER_TEN_KS,
            ),
        ),
    }
    shares = concept(
        "Entity Common Stock, Shares Outstanding",
        "shares",
        shares_outstanding
        or [
            fact("2026-10-17", 14_700_000_000, TEN_KS["2026-09-26"][0]),
            fact("2025-10-17", 14_840_000_000, TEN_KS["2025-09-27"][0], filed="2025-10-31"),
            fact("2026-07-18", 14_800_000_000, Q3_2026, form="10-Q", filed="2026-07-31"),
        ],
    )
    return {
        "cik": 320193,
        "entityName": "Apple Inc.",
        "facts": {
            "dei": {"EntityCommonStockSharesOutstanding": shares},
            "us-gaap": gaap | replaced,
        },
    }


EMPTY_FACTS: dict[str, object] = {"cik": "0000884394", "entityName": "", "facts": {}}


def entry(cik: int, facts: dict[str, object]) -> CompanyFactsEntry:
    body = json.dumps(facts).encode()
    return CompanyFactsEntry(
        cik=cik,
        entity_name=str(facts.get("entityName", "")),
        zip_entry_date=datetime(2026, 11, 28),
        json_bytes=len(body),
        body=gzip.compress(body),
    )


# start, end, value, form, filed, accession
Row = tuple[str, str, float, str, str, str]


def company_facts(
    name: str, *, eps_diluted: list[Row], covers: list[Row] | None = None
) -> dict[str, object]:
    """A company's diluted EPS and cover-page shares outstanding, from rows of its filings."""

    def rows(of: list[Row]) -> list[dict[str, object]]:
        return [
            fact(end, value, accession, start=start or None, form=form, filed=filed)
            for start, end, value, form, filed, accession in of
        ]

    facts: dict[str, object] = {
        "us-gaap": {
            "EarningsPerShareDiluted": concept(
                "Earnings Per Share, Diluted", "USD/shares", rows(eps_diluted)
            )
        }
    }
    if covers:
        facts["dei"] = {
            "EntityCommonStockSharesOutstanding": concept(
                "Entity Common Stock, Shares Outstanding", "shares", rows(covers)
            )
        }
    return {"entityName": name, "facts": facts}
