"""Company facts in the SEC's companyfacts format, a few real figures of Apple's each."""

from datetime import datetime
import gzip
import json

from edgar_mcp.persistence import CompanyFactsEntry

FY2026 = "0000320193-26-000026"
FY2025 = "0000320193-25-000079"
FY2018 = "0000320193-18-000145"
FY2017 = "0000320193-17-000070"
FY2016 = "0001628280-16-020309"
Q3_2026 = "0000320193-26-000020"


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


def concept(label: str, unit: str, *facts: dict[str, object]) -> dict[str, object]:
    return {"label": label, "units": {unit: list(facts)}}


APPLE_FACTS: dict[str, object] = {
    "cik": 320193,
    "entityName": "Apple Inc.",
    "facts": {
        "dei": {
            "EntityCommonStockSharesOutstanding": concept(
                "Entity Common Stock, Shares Outstanding",
                "shares",
                fact("2026-10-17", 14_700_000_000, FY2026),
                fact("2026-07-18", 14_800_000_000, Q3_2026, form="10-Q", filed="2026-07-31"),
            )
        },
        "us-gaap": {
            "SalesRevenueNet": concept(
                "Sales Revenue, Net",
                "USD",
                fact("2015-09-26", 233_715_000_000, FY2016, start="2014-09-28", filed="2016-10-26"),
                fact("2016-09-24", 215_639_000_000, FY2016, start="2015-09-27", filed="2016-10-26"),
                fact("2015-09-26", 233_715_000_000, FY2017, start="2014-09-28", filed="2017-11-03"),
                fact("2016-09-24", 215_639_000_000, FY2017, start="2015-09-27", filed="2017-11-03"),
                fact("2017-09-30", 229_234_000_000, FY2017, start="2016-10-01", filed="2017-11-03"),
            ),
            "Revenues": concept(
                "Revenues",
                "USD",
                fact("2018-09-29", 265_595_000_000, FY2018, start="2017-10-01", filed="2018-11-05"),
            ),
            "RevenueFromContractWithCustomerExcludingAssessedTax": concept(
                "Revenue from Contract with Customer, Excluding Assessed Tax",
                "USD",
                fact("2024-09-28", 391_035_000_000, FY2025, start="2023-10-01", filed="2025-10-31"),
                fact("2025-09-27", 416_161_000_000, FY2025, start="2024-09-29", filed="2025-10-31"),
                fact("2024-09-28", 391_035_000_000, FY2026, start="2023-10-01"),
                fact("2025-09-27", 416_161_000_000, FY2026, start="2024-09-29"),
                fact("2026-09-26", 478_834_000_000, FY2026, start="2025-09-28"),
                fact(
                    "2026-06-27",
                    98_000_000_000,
                    Q3_2026,
                    start="2026-03-29",
                    form="10-Q",
                    filed="2026-07-31",
                ),
                fact(
                    "2026-06-27",
                    320_000_000_000,
                    Q3_2026,
                    start="2025-09-28",
                    form="10-Q",
                    filed="2026-07-31",
                ),
            ),
            "Assets": concept(
                "Assets",
                "USD",
                fact("2025-09-27", 359_241_000_000, FY2026),
                fact("2026-09-26", 404_548_000_000, FY2026),
                fact("2026-06-27", 380_000_000_000, Q3_2026, form="10-Q", filed="2026-07-31"),
            ),
        },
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
