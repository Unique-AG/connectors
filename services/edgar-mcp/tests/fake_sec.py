"""A fake SEC answering the URLs the tools read with small copies of its public data, in its own
format. It keeps every request, so a test can count what reached the SEC.
"""

import asyncio
from collections.abc import Callable
import json

import httpx2

from edgar_mcp.contexts.company_facts.same_day import FINANCIAL_FORMS
from tests.fake_filings import FILING_PAGES
from tests.fake_search import FakeSearch

APPLE_CIK = 320193
FILING_FIELDS = (
    "accessionNumber",
    "filingDate",
    "reportDate",
    "form",
    "items",
    "primaryDocument",
    "primaryDocDescription",
)
APPLE_RECENT = [
    ("0001140361-26-045775", "2026-11-25", "2026-11-24", "4", "", "xslF345X06/form4.xml", "FORM 4"),
    (
        "0001140361-26-042798",
        "2026-11-09",
        "2026-11-05",
        "8-K",
        "8.01,9.01",
        "ef20085077_8k.htm",
        "",
    ),
    ("0000320193-26-000026", "2026-11-03", "2026-09-26", "10-K", "", "aapl-20260926.htm", "10-K"),
    (
        "0000320193-26-000024",
        "2026-11-02",
        "2026-11-02",
        "8-K",
        "2.02,9.01",
        "aapl-20261102.htm",
        "8-K",
    ),
    ("0000320193-26-000020", "2026-07-31", "2026-06-27", "10-Q", "", "aapl-20260627.htm", "10-Q"),
    ("0001140361-26-015711", "2026-04-20", "2026-04-17", "8-K", "5.02", "ef20071035_8k.htm", "8-K"),
    (
        "0000320193-25-000081",
        "2025-12-01",
        "2025-09-27",
        "10-K/A",
        "",
        "aapl-20250927a.htm",
        "10-K/A",
    ),
    ("0000320193-25-000079", "2025-10-31", "2025-09-27", "10-K", "", "aapl-20250927.htm", "10-K"),
]
APPLE_OLDER = [
    ("0001193125-15-356351", "2015-10-28", "2015-09-26", "10-K", "", "d17062d10k.htm", "10-K"),
    ("0001193125-14-383437", "2014-10-27", "2014-09-27", "10-K", "", "d783162d10k.htm", "10-K"),
]
APPLE_OLDER_PAGE = "CIK0000320193-submissions-001.json"


def filing_columns(rows: list[tuple[str, ...]]) -> dict[str, list[str]]:
    return {field: [row[index] for row in rows] for index, field in enumerate(FILING_FIELDS)}


def apple_submissions(recent: list[tuple[str, ...]] = APPLE_RECENT) -> dict[str, object]:
    return {
        "cik": "0000320193",
        "name": "Apple Inc.",
        "tickers": ["AAPL"],
        "exchanges": ["Nasdaq"],
        "sicDescription": "Electronic Computers",
        "fiscalYearEnd": "0925",
        "filings": {
            "recent": filing_columns(recent),
            "files": [
                {
                    "name": APPLE_OLDER_PAGE,
                    "filingCount": len(APPLE_OLDER),
                    "filingFrom": "2014-10-27",
                    "filingTo": "2015-10-28",
                }
            ],
        },
    }


def older_pages(pages: list[list[tuple[str, ...]]]) -> list[dict[str, object]]:
    """The `files` entries of a company's older pages, newest first, named `page-<n>.json`."""
    return [
        {
            "name": f"page-{number}.json",
            "filingCount": len(rows),
            "filingFrom": rows[-1][1],
            "filingTo": rows[0][1],
        }
        for number, rows in enumerate(pages, start=1)
    ]


COMPANY_TICKERS = {
    str(index): {"cik_str": cik, "ticker": ticker, "title": title}
    for index, (cik, ticker, title) in enumerate(
        [
            (320193, "AAPL", "Apple Inc."),
            (789019, "MSFT", "MICROSOFT CORP"),
            (1652044, "GOOGL", "Alphabet Inc."),
            (1067983, "BRK-B", "BERKSHIRE HATHAWAY INC"),
            (1652044, "GOOG", "Alphabet Inc."),
            (1067983, "BRK-A", "BERKSHIRE HATHAWAY INC"),
            (884394, "SPY", "SPDR S&P 500 ETF TRUST"),
            (1341317, "BWB", "Bridgewater Bancshares Inc"),
        ]
    )
}
FUND_TICKERS = {
    "fields": ["cik", "seriesId", "classId", "symbol"],
    "data": [
        [36405, "S000002848", "C000007806", "VTSAX"],
        [36405, "S000002848", "C000007808", "VTI"],
        [36405, "S000002839", "C000007760", "vfiax"],
    ],
}
VANGUARD_TRUST: dict[str, object] = {
    "cik": "0000036405",
    "name": "VANGUARD INDEX FUNDS",
    "tickers": [],
    "filings": {"recent": filing_columns([])},
}


class FakeSec:
    """Answers each known URL with its JSON, anything else with a 404, after `delay_seconds`, and
    keeps every request.
    """

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.delay_seconds: float = 0
        self.search: FakeSearch = FakeSearch()
        # Bodies that are not JSON, such as the latest-filings feed, by URL; filing pages are FILING_PAGES.
        self.pages: dict[str, bytes] = {
            current_filings_url(form): current_filings_feed() for form in FINANCIAL_FORMS
        }
        self.answers: dict[str, Callable[[], object]] = {
            "https://www.sec.gov/files/company_tickers.json": lambda: COMPANY_TICKERS,
            "https://www.sec.gov/files/company_tickers_mf.json": lambda: FUND_TICKERS,
            "https://data.sec.gov/submissions/CIK0000320193.json": apple_submissions,
            f"https://data.sec.gov/submissions/{APPLE_OLDER_PAGE}": lambda: filing_columns(
                APPLE_OLDER
            ),
            "https://data.sec.gov/submissions/CIK0000036405.json": lambda: VANGUARD_TRUST,
        }

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        await asyncio.sleep(self.delay_seconds)
        if request.url.host == "efts.sec.gov":
            return self.search(request)
        if (
            page := FILING_PAGES.get(str(request.url), self.pages.get(str(request.url)))
        ) is not None:
            kind = "application/xml" if page.startswith(b"<?xml") else "text/html"
            return httpx2.Response(200, content=page, headers={"Content-Type": kind})
        answer = self.answers.get(str(request.url))
        if answer is None:
            return httpx2.Response(404)
        return httpx2.Response(200, content=json.dumps(answer()).encode())

    def serve_apple(
        self, recent: list[tuple[str, ...]], older: list[list[tuple[str, ...]]] | None = None
    ) -> None:
        """Answers for Apple with these filings instead: `recent`, then `older` in pages."""
        pages = older or []
        submissions = apple_submissions(recent)
        submissions["filings"] = {"recent": filing_columns(recent), "files": older_pages(pages)}
        self.answers["https://data.sec.gov/submissions/CIK0000320193.json"] = lambda: submissions
        for number, rows in enumerate(pages, start=1):
            columns = filing_columns(rows)
            self.answers[f"https://data.sec.gov/submissions/page-{number}.json"] = (
                lambda columns=columns: columns
            )

    def urls(self) -> list[str]:
        return [str(request.url) for request in self.requests]


def current_filings_url(form: str, *, start: int = 0) -> str:
    return (
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&owner=include"
        f"&type={form}&start={start}&count=100&output=atom"
    )


def current_filings_feed(*filings: tuple[str, int, str, str]) -> bytes:
    """The SEC's Atom feed of the latest filings, each given as (form, CIK, accession, time)."""
    entries = "".join(
        f"""<entry>
<title>{form} - Filer {cik} ({cik:010}) (Filer)</title>
<link rel="alternate" type="text/html"
 href="{_archive(cik, accession)}/{accession}-index.htm"/>
<summary type="html"> &lt;b&gt;AccNo:&lt;/b&gt; {accession}</summary>
<updated>{accepted}</updated>
<category scheme="https://www.sec.gov/" label="form type" term="{form}"/>
<id>urn:tag:sec.gov,2008:accession-number={accession}</id>
</entry>"""
        for form, cik, accession, accepted in filings
    )
    return (
        '<?xml version="1.0" encoding="ISO-8859-1" ?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom"><title>Latest Filings</title>'
        f"{entries}</feed>"
    ).encode("latin-1")


def _archive(cik: int, accession: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
