"""Fictional 13F filings in the SEC's shapes: a manager, a bank and a busy filer."""

from datetime import date
from datetime import timedelta

from tests.fake_filings import index_page
from tests.fake_sec import filing_columns

MANAGER_CIK = 1234500
BANK_CIK = 1234600
BUSY_CIK = 1234700
Q3_2026 = "0001234500-26-000030"
Q2_2026 = "0001234500-26-000020"
Q2_2026_NEW_HOLDINGS = "0001234500-26-000025"
Q1_2026 = "0001234500-26-000010"
Q1_2026_RESTATED = "0001234500-26-000015"
Q4_2025_ONLY_AMENDMENT = "0001234500-26-000002"
Q3_2025 = "0001234500-25-000030"
Q2_2025_IN_THOUSANDS = "0001234500-25-000020"
Q3_2025_UNSTRUCTURED_AMENDMENT = "0001234500-25-000035"
Q3_2022 = "0001234500-22-000003"
Q3_2012 = "0001234500-12-000003"

_FILINGS = [
    ("0001234500-27-000001", "2027-02-12", "2026-12-31", "13F-NT"),
    (Q3_2026, "2026-11-14", "2026-09-30", "13F-HR"),
    (Q2_2026_NEW_HOLDINGS, "2026-09-01", "2026-06-30", "13F-HR/A"),
    (Q2_2026, "2026-08-14", "2026-06-30", "13F-HR"),
    (Q1_2026_RESTATED, "2026-06-01", "2026-03-31", "13F-HR/A"),
    (Q1_2026, "2026-05-15", "2026-03-31", "13F-HR"),
    (Q4_2025_ONLY_AMENDMENT, "2026-02-20", "2025-12-31", "13F-HR/A"),
    (Q3_2025_UNSTRUCTURED_AMENDMENT, "2025-12-01", "2025-09-30", "13F-HR/A"),
    (Q3_2025, "2025-11-14", "2025-09-30", "13F-HR"),
    (Q2_2025_IN_THOUSANDS, "2025-08-14", "2025-06-30", "13F-HR"),
    (Q3_2022, "2022-11-14", "2022-09-30", "13F-HR"),
    (Q3_2012, "2012-11-14", "2012-09-30", "13F-HR"),
]


def document_url(accession: str, file: str, *, cik: int = MANAGER_CIK) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{file}"


def manager_submissions() -> dict[str, object]:
    rows = [
        (accession, filed, period, form, "", "primary_doc.xml", form)
        for accession, filed, period, form in _FILINGS
    ]
    return {
        "cik": f"{MANAGER_CIK:010}",
        "name": "Example Capital Management LLC",
        "tickers": [],
        "filings": {"recent": filing_columns(rows)},
    }


def _cover(
    period: str,
    *,
    amendment: str | None = None,
    combination_with: tuple[str, ...] = (),
    summary: tuple[int, int] | None = None,
    confidential: bool = False,
) -> bytes:
    """`summary`: the summary page's row count and total value."""
    amended = (
        f"<isAmendment>true</isAmendment><amendmentInfo><amendmentType>{amendment}"
        "</amendmentType></amendmentInfo>"
        if amendment
        else "<isAmendment>false</isAmendment>"
    )
    report = "13F COMBINATION REPORT" if combination_with else "13F HOLDINGS REPORT"
    others = "".join(
        f"<otherManager><form13FFileNumber>028-0000{number}</form13FFileNumber><name>{name}</name>"
        "</otherManager>"
        for number, name in enumerate(combination_with, start=1)
    )
    entries, total = summary or (None, None)
    summary_page = (
        f"<summaryPage><tableEntryTotal>{entries}</tableEntryTotal><tableValueTotal>{total}"
        f"</tableValueTotal><isConfidentialOmitted>{str(confidential).lower()}"
        "</isConfidentialOmitted></summaryPage>"
        if summary
        else ""
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/thirteenffiler">'
        f"<formData><coverPage><reportCalendarOrQuarter>{period}</reportCalendarOrQuarter>"
        f"{amended}<filingManager><name>Example Capital Management LLC</name></filingManager>"
        f"<reportType>{report}</reportType>"
        f"{f'<otherManagersInfo>{others}</otherManagersInfo>' if others else ''}"
        f"</coverPage>{summary_page}</formData></edgarSubmission>"
    ).encode()


def _row(issuer: str, cusip: str, *, value: int, shares: int, other: str = "") -> str:
    return (
        f"<ns1:infoTable><ns1:nameOfIssuer>{issuer}</ns1:nameOfIssuer>"
        f"<ns1:titleOfClass>COM</ns1:titleOfClass><ns1:cusip>{cusip}</ns1:cusip>"
        f"<ns1:value>{value}</ns1:value><ns1:shrsOrPrnAmt><ns1:sshPrnamt>{shares}</ns1:sshPrnamt>"
        "<ns1:sshPrnamtType>SH</ns1:sshPrnamtType></ns1:shrsOrPrnAmt>"
        "<ns1:investmentDiscretion>DFND</ns1:investmentDiscretion>"
        + (f"<ns1:otherManager>{other}</ns1:otherManager>" if other else "")
        + f"<ns1:votingAuthority><ns1:Sole>{shares}</ns1:Sole><ns1:Shared>0</ns1:Shared>"
        "<ns1:None>0</ns1:None></ns1:votingAuthority></ns1:infoTable>"
    )


def _table(*rows: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><ns1:informationTable '
        'xmlns:ns1="http://www.sec.gov/edgar/document/thirteenf/informationtable">'
        + "".join(rows)
        + "</ns1:informationTable>"
    ).encode()


def _filing(
    accession: str, *, form: str, filed: str, period: str, cik: int = MANAGER_CIK
) -> dict[str, bytes]:
    return {
        document_url(accession, f"{accession}-index.htm", cik=cik): index_page(
            form=form,
            filed=filed,
            period=period,
            items="",
            rows=[
                ("primary_doc.html", form, ""),
                ("primary_doc.xml", form, ""),
                ("table.html", "INFORMATION TABLE", "INFORMATION TABLE FOR FORM 13F"),
                ("table.xml", "INFORMATION TABLE", "INFORMATION TABLE FOR FORM 13F"),
            ],
        )
    }


def _documents(
    accession: str, cover: bytes, table: bytes, *, cik: int = MANAGER_CIK
) -> dict[str, bytes]:
    return {
        document_url(accession, "primary_doc.xml", cik=cik): cover,
        document_url(accession, "table.xml", cik=cik): table,
    }


HOLDINGS_PAGES: dict[str, bytes] = {
    **_filing(Q3_2026, form="13F-HR", filed="2026-11-14", period="2026-09-30"),
    **_documents(
        Q3_2026,
        _cover("09-30-2026", summary=(3, 9_000_000)),
        _table(
            _row("NORTHWIND TRADERS", "123456789", value=3_000_000, shares=30_000),
            _row("CONTOSO LTD", "987654321", value=5_000_000, shares=10_000),
            _row("NORTHWIND TRADERS", "123456789", value=1_000_000, shares=10_000, other="2"),
        ),
    ),
    **_filing(Q2_2026, form="13F-HR", filed="2026-08-14", period="2026-06-30"),
    **_documents(
        Q2_2026,
        _cover(
            "06-30-2026",
            summary=(1, 4_000_000),
            confidential=True,
            combination_with=("Northwind Advisors LLC",),
        ),
        _table(_row("CONTOSO LTD", "987654321", value=4_000_000, shares=10_000)),
    ),
    **_filing(Q2_2026_NEW_HOLDINGS, form="13F-HR/A", filed="2026-09-01", period="2026-06-30"),
    **_documents(
        Q2_2026_NEW_HOLDINGS,
        _cover("06-30-2026", amendment="NEW HOLDINGS"),
        _table(_row("FABRIKAM INC", "111111111", value=500_000, shares=1_000)),
    ),
    **_filing(Q1_2026, form="13F-HR", filed="2026-05-15", period="2026-03-31"),
    **_documents(
        Q1_2026,
        _cover("03-31-2026"),
        _table(_row("CONTOSO LTD", "987654321", value=1, shares=1)),
    ),
    **_filing(Q1_2026_RESTATED, form="13F-HR/A", filed="2026-06-01", period="2026-03-31"),
    **_documents(
        Q1_2026_RESTATED,
        _cover("03-31-2026", amendment="RESTATEMENT", summary=(2, 7_000_000)),
        _table(_row("CONTOSO LTD", "987654321", value=3_500_000, shares=10_000)),
    ),
    **_filing(Q4_2025_ONLY_AMENDMENT, form="13F-HR/A", filed="2026-02-20", period="2025-12-31"),
    **_documents(
        Q4_2025_ONLY_AMENDMENT,
        _cover("12-31-2025", amendment="NEW HOLDINGS"),
        _table(_row("FABRIKAM INC", "111111111", value=700_000, shares=1_000)),
    ),
    **_filing(Q3_2022, form="13F-HR", filed="2022-11-14", period="2022-09-30"),
    **_documents(
        Q3_2022,
        _cover("09-30-2022"),
        _table(_row("CONTOSO LTD", "987654321", value=2_500, shares=10_000)),
    ),
    **_filing(Q3_2025, form="13F-HR", filed="2025-11-14", period="2025-09-30"),
    **_documents(
        Q3_2025,
        _cover("09-30-2025"),
        _table(
            _row("CONTOSO LTD", "987654321", value=3_000_000, shares=10_000),
            _row("CONTOSO LTD", "987654321", value=2_000_000, shares=7_000),
            _row("NORTHWIND TRADERS", "123456789", value=1_000_000, shares=10_000),
        ),
    ),
    **_filing(Q2_2025_IN_THOUSANDS, form="13F-HR", filed="2025-08-14", period="2025-06-30"),
    **_documents(
        Q2_2025_IN_THOUSANDS,
        _cover("06-30-2025"),
        _table(
            _row("CONTOSO LTD", "987654321", value=400, shares=10_000),
            _row("NORTHWIND TRADERS", "123456789", value=300, shares=10_000),
            _row("FABRIKAM INC", "111111111", value=500_000, shares=1_000),
        ),
    ),
    document_url(Q3_2025_UNSTRUCTURED_AMENDMENT, f"{Q3_2025_UNSTRUCTURED_AMENDMENT}-index.htm"): (
        index_page(
            form="13F-HR/A",
            filed="2025-12-01",
            period="2025-09-30",
            items="",
            rows=[("form13fa.txt", "13F-HR/A", "")],
        )
    ),
    document_url(Q3_2012, f"{Q3_2012}-index.htm"): index_page(
        form="13F-HR",
        filed="2012-11-14",
        period="2012-09-30",
        items="",
        rows=[("form13f.txt", "13F-HR", "")],
    ),
}


type _Row = tuple[str, str, str, str, str, str, str]

BANK_Q3_2026 = "0001234600-26-000900"
BANK_Q3_2024 = "0001234600-24-000900"
BANK_Q3_2024_RESTATED = "0001234600-25-000900"
_BANK_FORMS = {
    "2024-11-08": (BANK_Q3_2024, "2024-09-30", "13F-HR"),
    "2025-10-20": (BANK_Q3_2024_RESTATED, "2024-09-30", "13F-HR/A"),
}


def _bank_row(cik: int, day: date, number: int, *, form: str = "424B2", period: str = "") -> _Row:
    accession = f"{cik:010}-{day.year % 100:02}-{number:06}"
    return (accession, day.isoformat(), period or day.isoformat(), form, "", "doc.htm", form)


def _filer(
    cik: int, name: str, *, recent: list[_Row], pages: list[list[_Row]]
) -> dict[str, object]:
    """Its submissions and older pages by URL, newest first, as `FakeSec.answers` takes them."""
    names = [f"CIK{cik:010}-submissions-{number:03}.json" for number in range(1, len(pages) + 1)]
    submissions: dict[str, object] = {
        "cik": f"{cik:010}",
        "name": name,
        "tickers": [],
        "filings": {
            "recent": filing_columns(list(recent)),
            "files": [
                {
                    "name": page_name,
                    "filingCount": len(rows),
                    "filingFrom": rows[-1][1],
                    "filingTo": rows[0][1],
                }
                for page_name, rows in zip(names, pages, strict=True)
            ],
        },
    }
    return {
        f"https://data.sec.gov/submissions/CIK{cik:010}.json": submissions,
        **{
            f"https://data.sec.gov/submissions/{page_name}": filing_columns(list(rows))
            for page_name, rows in zip(names, pages, strict=True)
        },
    }


def _bank_month(year: int, month: int, number: int) -> list[_Row]:
    """A month of a bank's filings, newest first: notes on the 28th and the 1st, and a 13F."""
    rows = [_bank_row(BANK_CIK, date(year, month, 28), number)]
    for filed, (accession, period, form) in _BANK_FORMS.items():
        day = date.fromisoformat(filed)
        if (day.year, day.month) == (year, month):
            rows.append((accession, filed, period, form, "", "primary_doc.xml", form))
    rows.append(_bank_row(BANK_CIK, date(year, month, 1), number + 1))
    return rows


def _months_back(year: int, month: int, count: int) -> list[tuple[int, int]]:
    months: list[tuple[int, int]] = []
    for _ in range(count):
        months.append((year, month))
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return months


BANK_FILES: dict[str, object] = _filer(
    BANK_CIK,
    "Example Bancorp",
    recent=[
        _bank_row(BANK_CIK, date(2026, 11, 28), 1),
        (BANK_Q3_2026, "2026-11-13", "2026-09-30", "13F-HR", "", "primary_doc.xml", "13F-HR"),
        _bank_row(BANK_CIK, date(2026, 6, 1), 2),
        _bank_row(BANK_CIK, date(2025, 12, 1), 3),
    ],
    # One page a month, from 2025-11 back to 2024-08.
    pages=[
        _bank_month(year, month, number=10 * index)
        for index, (year, month) in enumerate(_months_back(2025, 11, 16), start=1)
    ],
)
_WEEK = timedelta(days=7)
BUSY_Q1_2025 = "0001234700-25-000900"
BUSY_FILES: dict[str, object] = _filer(
    BUSY_CIK,
    "Example Busy Holdings",
    recent=[_bank_row(BUSY_CIK, date(2026, 11, 28), 1)],
    # One page a week through 2025-Q1's due window, the report in the oldest.
    pages=[
        [
            _bank_row(BUSY_CIK, date(2025, 5, 19) - week * _WEEK, 10 * week + 10),
            _bank_row(BUSY_CIK, date(2025, 5, 16) - week * _WEEK, 10 * week + 11),
        ]
        for week in range(7)
    ]
    + [
        [
            (BUSY_Q1_2025, "2025-04-07", "2025-03-31", "13F-HR", "", "primary_doc.xml", "13F-HR"),
            _bank_row(BUSY_CIK, date(2025, 4, 1), 99),
        ]
    ],
)
AMENDER_CIK = 1234800
# Nine amendments for an old quarter filed after its latest original: more than a latest read.
AMENDER_FILES: dict[str, object] = _filer(
    AMENDER_CIK,
    "Example Amending Advisers",
    recent=[
        _bank_row(
            AMENDER_CIK,
            date(2026, 11, 2) - month * timedelta(days=30),
            10 + month,
            form="13F-HR/A",
            period="2024-09-30",
        )
        for month in range(9)
    ]
    + [_bank_row(AMENDER_CIK, date(2026, 2, 13), 1, form="13F-HR", period="2025-12-31")],
    pages=[],
)
LATE_CIK = 1234900
LATE_Q3_2026 = "0001234900-26-000030"
# An original for a quarter of two years ago, filed after the latest quarter's report and the
# amendments that followed it.
LATE_FILES: dict[str, object] = _filer(
    LATE_CIK,
    "Example Late Filer LLC",
    recent=[
        (
            "0001234900-26-000040",
            "2026-11-20",
            "2024-12-31",
            "13F-HR",
            "",
            "primary_doc.xml",
            "13F-HR",
        ),
        *(
            _bank_row(LATE_CIK, date(2026, 11, day), day, form="13F-HR/A", period="2023-03-31")
            for day in (18, 17, 16)
        ),
        (LATE_Q3_2026, "2026-11-13", "2026-09-30", "13F-HR", "", "primary_doc.xml", "13F-HR"),
    ],
    pages=[],
)
LATE_PAGES: dict[str, bytes] = {
    **_filing(LATE_Q3_2026, form="13F-HR", filed="2026-11-13", period="2026-09-30", cik=LATE_CIK),
    **_documents(
        LATE_Q3_2026,
        _cover("09-30-2026"),
        _table(_row("CONTOSO LTD", "987654321", value=1_000_000, shares=10_000)),
        cik=LATE_CIK,
    ),
}
BANK_PAGES: dict[str, bytes] = {
    **_filing(BANK_Q3_2024, form="13F-HR", filed="2024-11-08", period="2024-09-30", cik=BANK_CIK),
    **_documents(
        BANK_Q3_2024,
        _cover("09-30-2024"),
        _table(_row("CONTOSO LTD", "987654321", value=1_000, shares=10)),
        cik=BANK_CIK,
    ),
    **_filing(
        BANK_Q3_2024_RESTATED,
        form="13F-HR/A",
        filed="2025-10-20",
        period="2024-09-30",
        cik=BANK_CIK,
    ),
    **_documents(
        BANK_Q3_2024_RESTATED,
        _cover("09-30-2024", amendment="RESTATEMENT"),
        _table(_row("CONTOSO LTD", "987654321", value=2_000, shares=10)),
        cik=BANK_CIK,
    ),
}
