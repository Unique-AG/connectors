"""A fictional institutional manager's 13F-HR filings, in the SEC's shapes: a quarter with one
security split over two rows, an amendment that only adds holdings, a restatement, a filing from
when values were in thousands, and one from before the XML information table.
"""

from tests.fake_filings import index_page
from tests.fake_sec import filing_columns

MANAGER_CIK = 1234500
_ARCHIVE = f"https://www.sec.gov/Archives/edgar/data/{MANAGER_CIK}"
Q3_2026 = "0001234500-26-000030"
Q2_2026 = "0001234500-26-000020"
Q2_2026_NEW_HOLDINGS = "0001234500-26-000025"
Q1_2026 = "0001234500-26-000010"
Q1_2026_RESTATED = "0001234500-26-000015"
Q4_2025_ONLY_AMENDMENT = "0001234500-26-000002"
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
    (Q3_2022, "2022-11-14", "2022-09-30", "13F-HR"),
    (Q3_2012, "2012-11-14", "2012-09-30", "13F-HR"),
]


def document_url(accession: str, file: str) -> str:
    return f"{_ARCHIVE}/{accession.replace('-', '')}/{file}"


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


def _cover(period: str, *, amendment: str | None = None) -> bytes:
    amended = (
        f"<isAmendment>true</isAmendment><amendmentInfo><amendmentType>{amendment}"
        "</amendmentType></amendmentInfo>"
        if amendment
        else "<isAmendment>false</isAmendment>"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/thirteenffiler">'
        f"<formData><coverPage><reportCalendarOrQuarter>{period}</reportCalendarOrQuarter>"
        f"{amended}<filingManager><name>Example Capital Management LLC</name></filingManager>"
        "</coverPage></formData></edgarSubmission>"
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


def _filing(accession: str, *, form: str, filed: str, period: str) -> dict[str, bytes]:
    folder = f"{_ARCHIVE}/{accession.replace('-', '')}"
    return {
        f"{folder}/{accession}-index.htm": index_page(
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


def _documents(accession: str, cover: bytes, table: bytes) -> dict[str, bytes]:
    folder = f"{_ARCHIVE}/{accession.replace('-', '')}"
    return {f"{folder}/primary_doc.xml": cover, f"{folder}/table.xml": table}


HOLDINGS_PAGES: dict[str, bytes] = {
    **_filing(Q3_2026, form="13F-HR", filed="2026-11-14", period="2026-09-30"),
    **_documents(
        Q3_2026,
        _cover("09-30-2026"),
        _table(
            _row("NORTHWIND TRADERS", "123456789", value=3_000_000, shares=30_000),
            _row("CONTOSO LTD", "987654321", value=5_000_000, shares=10_000),
            _row("NORTHWIND TRADERS", "123456789", value=1_000_000, shares=10_000, other="2"),
        ),
    ),
    **_filing(Q2_2026, form="13F-HR", filed="2026-08-14", period="2026-06-30"),
    **_documents(
        Q2_2026,
        _cover("06-30-2026"),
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
        _cover("03-31-2026", amendment="RESTATEMENT"),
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
    f"{_ARCHIVE}/000123450012000003/{Q3_2012}-index.htm": index_page(
        form="13F-HR",
        filed="2012-11-14",
        period="2012-09-30",
        items="",
        rows=[("form13f.txt", "13F-HR", "")],
    ),
}
