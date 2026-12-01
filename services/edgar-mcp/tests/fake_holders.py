"""Schedules 13D and 13G about Apple, from fictional holders: structured ones as the SEC's
`primary_doc.xml`, a free-text one by its index page, and some the tool must leave out.
"""

from tests.fake_sec import APPLE_RECENT

ARCHIVE = "https://www.sec.gov/Archives/edgar/data"
APPLE_ARCHIVE = f"{ARCHIVE}/320193"
STRUCTURED = "xslSCHEDULE_13G_X02/primary_doc.xml"


def schedule_13g(
    *,
    filer: str,
    issuer: str = "0000320193",
    persons: list[tuple[str, str, str]],
    total: tuple[str, str] | None = None,
    security: str = "Common Stock",
) -> bytes:
    """A Schedule 13G whose `persons` are (name, shares, percent); `total` is Item 4's."""
    rows = "".join(
        f"<coverPageHeaderReportingPersonDetails><reportingPersonName>{name}</reportingPersonName>"
        "<reportingPersonBeneficiallyOwnedAggregateNumberOfShares>"
        f"{shares}</reportingPersonBeneficiallyOwnedAggregateNumberOfShares>"
        f"<classPercent>{percent}</classPercent></coverPageHeaderReportingPersonDetails>"
        for name, shares, percent in persons
    )
    shares, percent = total or ("See the cover pages", "See the cover pages")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g">'
        "<headerData><submissionType>SCHEDULE 13G</submissionType><filerInfo><filer>"
        f"<filerCredentials><cik>{filer}</cik></filerCredentials></filer></filerInfo>"
        "</headerData><formData><coverPageHeader>"
        f"<securitiesClassTitle>{security}</securitiesClassTitle>"
        "<eventDateRequiresFilingThisStatement>03/31/2026</eventDateRequiresFilingThisStatement>"
        f"<issuerInfo><issuerCik>{issuer}</issuerCik></issuerInfo></coverPageHeader>{rows}"
        f"<items><item4><amountBeneficiallyOwned>{shares}</amountBeneficiallyOwned>"
        f"<classPercent>{percent}</classPercent></item4></items>"
        "</formData></edgarSubmission>"
    ).encode()


def schedule_13d(*, filer: str, persons: list[tuple[str, str, str, str]]) -> bytes:
    """A Schedule 13D about Apple whose `persons` are (CIK, name, shares, percent)."""
    rows = "".join(
        f"<reportingPersonInfo><reportingPersonCIK>{cik}</reportingPersonCIK>"
        f"<reportingPersonName>{name}</reportingPersonName>"
        f"<aggregateAmountOwned>{shares}</aggregateAmountOwned>"
        f"<percentOfClass>{percent}</percentOfClass></reportingPersonInfo>"
        for cik, name, shares, percent in persons
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13D">'
        "<headerData><submissionType>SCHEDULE 13D</submissionType><filerInfo><filer>"
        f"<filerCredentials><cik>{filer}</cik></filerCredentials></filer></filerInfo></headerData>"
        "<formData><coverPageHeader><securitiesClassTitle>Common Stock</securitiesClassTitle>"
        "<dateOfEvent>02/02/2026</dateOfEvent>"
        "<issuerInfo><issuerCIK>0000320193</issuerCIK></issuerInfo></coverPageHeader>"
        f"<reportingPersons>{rows}</reportingPersons></formData></edgarSubmission>"
    ).encode()


def free_text_index(*, form: str, filed: str, holder: str, cik: str) -> bytes:
    return (
        f'<html><body><div id="formName"><strong>Form {form}</strong> - Statement of '
        "Beneficial Ownership</div>"
        f'<div class="infoHead">Filing Date</div><div class="info">{filed}</div>'
        '<span class="companyName">Apple Inc. (Subject) CIK: <a href="#">0000320193 (see all '
        f'company filings)</a></span><span class="companyName">{holder} (Filed by) '
        f'CIK: <a href="#">{cik} (see all company filings)</a></span>'
        f'<table class="tableFile"><tr><td>1</td><td>{form}</td>'
        f'<td><a href="/x/d1.htm">d1.htm</a></td><td>{form}</td><td>9000</td></tr>'
        "</table></body></html>"
    ).encode()


# Accession, filing date, form, primary document and what the SEC serves for it, newest first.
HOLDER_FILINGS: list[tuple[str, str, str, str, str, bytes]] = [
    (
        "0009100001-26-000010",
        "2026-04-29",
        "SCHEDULE 13G",
        STRUCTURED,
        "primary_doc.xml",
        schedule_13g(
            filer="0009100001",
            persons=[("Example Capital Management", "1099168953", "7.48")],
            total=("1099168953", "7.48"),
        ),
    ),
    (
        "0009100002-26-000020",
        "2026-03-26",
        "SCHEDULE 13G/A",
        STRUCTURED,
        "primary_doc.xml",
        schedule_13g(filer="0009100002", persons=[("Example Group", "0", "0")]),
    ),
    (
        "0009100003-26-000030",
        "2026-02-10",
        "SCHEDULE 13D",
        "xslSCHEDULE_13D_X02/primary_doc.xml",
        "primary_doc.xml",
        schedule_13d(
            filer="0009100003",
            persons=[
                ("0009100003", "Example Activist LP", "80000000.00", "5.2"),
                ("0009100007", "Example Activist GP LLC", "1000.00", "0.1"),
            ],
        ),
    ),
    (
        "0009100005-26-000040",
        "2026-01-20",
        "SCHEDULE 13G",
        STRUCTURED,
        "primary_doc.xml",
        schedule_13g(filer="0000320193", issuer="0009100006", persons=[("Apple Inc.", "100", "6")]),
    ),
    (
        "0000320193-26-000050",
        "2026-01-15",
        "SCHEDULE 13G",
        STRUCTURED,
        "primary_doc.xml",
        schedule_13g(filer="0000320193", issuer="0009100009", persons=[("Apple Inc.", "100", "7")]),
    ),
    (
        "0000320193-25-000060",
        "2025-09-15",
        "SCHEDULE 13D",
        "xslSCHEDULE_13D_X02/primary_doc.xml",
        "primary_doc.xml",
        schedule_13d(
            filer="0009100008",
            persons=[("0009100008", "Example Founder", "60000000.00", "12.5")],
        ),
    ),
    (
        "0009100002-25-000011",
        "2025-07-29",
        "SCHEDULE 13G/A",
        STRUCTURED,
        "primary_doc.xml",
        schedule_13g(filer="0009100002", persons=[("Example Group", "1415826462", "9.47")]),
    ),
    (
        "0001193125-24-036431",
        "2024-02-14",
        "SC 13G/A",
        "d1sc13ga.htm",
        "0001193125-24-036431-index.htm",
        free_text_index(
            form="SC 13G/A", filed="2024-02-14", holder="EXAMPLE HOLDINGS INC", cik="0009100004"
        ),
    ),
]


def with_holders(
    filings: list[tuple[str, str, str, str, str, bytes]],
) -> list[tuple[str, ...]]:
    """Apple's recent filings with `filings` among them, newest first."""
    return sorted(
        [
            *(
                (accession, filed, "", form, "", document, "")
                for accession, filed, form, document, _, _ in filings
            ),
            *APPLE_RECENT,
        ],
        key=lambda row: row[1],
        reverse=True,
    )


def pages(filings: list[tuple[str, str, str, str, str, bytes]]) -> dict[str, bytes]:
    return {
        f"{APPLE_ARCHIVE}/{accession.replace('-', '')}/{file}": body
        for accession, _, _, _, file, body in filings
    }
