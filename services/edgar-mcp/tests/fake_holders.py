"""Schedules 13D and 13G about Apple, from fictional holders: structured ones as the SEC's
`primary_doc.xml`, a free-text one by its index page, and two the tool must leave out.
"""

from tests.fake_sec import APPLE_RECENT

ARCHIVE = "https://www.sec.gov/Archives/edgar/data/320193"


def schedule_13g(*, filer: str, issuer: str, name: str, shares: str, percent: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g">'
        "<headerData><submissionType>SCHEDULE 13G</submissionType><filerInfo><filer>"
        f"<filerCredentials><cik>{filer}</cik></filerCredentials></filer></filerInfo>"
        "</headerData><formData><coverPageHeader>"
        "<securitiesClassTitle>Common Stock</securitiesClassTitle>"
        "<eventDateRequiresFilingThisStatement>03/31/2026</eventDateRequiresFilingThisStatement>"
        f"<issuerInfo><issuerCik>{issuer}</issuerCik></issuerInfo></coverPageHeader>"
        f"<coverPageHeaderReportingPersonDetails><reportingPersonName>{name}</reportingPersonName>"
        "<reportingPersonBeneficiallyOwnedAggregateNumberOfShares>"
        f"{shares}</reportingPersonBeneficiallyOwnedAggregateNumberOfShares>"
        f"<classPercent>{percent}</classPercent></coverPageHeaderReportingPersonDetails>"
        "</formData></edgarSubmission>"
    ).encode()


SCHEDULE_13D = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13D">'
    b"<headerData><submissionType>SCHEDULE 13D</submissionType><filerInfo><filer>"
    b"<filerCredentials><cik>0009100003</cik></filerCredentials></filer></filerInfo></headerData>"
    b"<formData><coverPageHeader><securitiesClassTitle>Common Stock</securitiesClassTitle>"
    b"<dateOfEvent>02/02/2026</dateOfEvent>"
    b"<issuerInfo><issuerCIK>0000320193</issuerCIK></issuerInfo></coverPageHeader>"
    b"<reportingPersons>"
    b"<reportingPersonInfo><reportingPersonCIK>0009100003</reportingPersonCIK>"
    b"<reportingPersonName>Example Activist LP</reportingPersonName>"
    b"<aggregateAmountOwned>80000000.00</aggregateAmountOwned>"
    b"<percentOfClass>5.2</percentOfClass></reportingPersonInfo>"
    b"<reportingPersonInfo><reportingPersonCIK>0009100007</reportingPersonCIK>"
    b"<reportingPersonName>Example Activist GP LLC</reportingPersonName>"
    b"<aggregateAmountOwned>1000.00</aggregateAmountOwned>"
    b"<percentOfClass>0.1</percentOfClass></reportingPersonInfo>"
    b"</reportingPersons></formData></edgarSubmission>"
)

FREE_TEXT_INDEX = (
    b'<html><body><div id="formName"><strong>Form SC 13G/A</strong> - Statement of '
    b"Beneficial Ownership</div>"
    b'<div class="infoHead">Filing Date</div><div class="info">2024-02-14</div>'
    b'<span class="companyName">Apple Inc. (Subject) CIK: <a href="#">0000320193 (see all '
    b'company filings)</a></span><span class="companyName">EXAMPLE HOLDINGS INC (Filed by) '
    b'CIK: <a href="#">0009100004 (see all company filings)</a></span>'
    b'<table class="tableFile"><tr><td>1</td><td>SC 13G/A</td>'
    b'<td><a href="/x/d1sc13ga.htm">d1sc13ga.htm</a></td><td>SC 13G/A</td><td>9000</td></tr>'
    b"</table></body></html>"
)

STRUCTURED = "xslSCHEDULE_13G_X02/primary_doc.xml"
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
            issuer="0000320193",
            name="Example Capital Management",
            shares="1099168953",
            percent="7.48",
        ),
    ),
    (
        "0009100002-26-000020",
        "2026-03-26",
        "SCHEDULE 13G/A",
        STRUCTURED,
        "primary_doc.xml",
        schedule_13g(
            filer="0009100002", issuer="0000320193", name="Example Group", shares="0", percent="0"
        ),
    ),
    (
        "0009100003-26-000030",
        "2026-02-10",
        "SCHEDULE 13D",
        "xslSCHEDULE_13D_X02/primary_doc.xml",
        "primary_doc.xml",
        SCHEDULE_13D,
    ),
    (
        "0009100005-26-000040",
        "2026-01-20",
        "SCHEDULE 13G",
        STRUCTURED,
        "primary_doc.xml",
        schedule_13g(
            filer="0000320193",
            issuer="0009100006",
            name="Apple Inc.",
            shares="100",
            percent="6",
        ),
    ),
    ("0000320193-26-000050", "2026-01-15", "SCHEDULE 13G", STRUCTURED, "primary_doc.xml", b""),
    (
        "0009100002-25-000011",
        "2025-07-29",
        "SCHEDULE 13G/A",
        STRUCTURED,
        "primary_doc.xml",
        schedule_13g(
            filer="0009100002",
            issuer="0000320193",
            name="Example Group",
            shares="1415826462",
            percent="9.47",
        ),
    ),
    (
        "0001193125-24-036431",
        "2024-02-14",
        "SC 13G/A",
        "d1sc13ga.htm",
        "0001193125-24-036431-index.htm",
        FREE_TEXT_INDEX,
    ),
]

APPLE_WITH_HOLDERS = sorted(
    [
        *(
            (accession, filed, "", form, "", document, "")
            for accession, filed, form, document, _, _ in HOLDER_FILINGS
        ),
        *APPLE_RECENT,
    ],
    key=lambda row: row[1],
    reverse=True,
)
HOLDER_PAGES = {
    f"{ARCHIVE}/{accession.replace('-', '')}/{file}": body
    for accession, _, _, _, file, body in HOLDER_FILINGS
}
