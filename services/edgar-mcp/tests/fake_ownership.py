"""Forms 3 and 4 in the SEC's ownership XML, for fictional insiders of Apple, and the filing
list rows that point to them.
"""

from tests.fake_sec import APPLE_RECENT

ARCHIVE = "https://www.sec.gov/Archives/edgar/data/320193"


def ownership_xml(
    *,
    form: str,
    owner: tuple[str, str, str],
    transactions: list[tuple[str, str, str, str, str, str]],
    issuer: tuple[str, str] = ("0000320193", "Apple Inc."),
) -> bytes:
    """`owner`: CIK, name and the relationship's XML. `transactions`: security, date, code,
    shares, price and A or D, each a non-derivative transaction held directly.
    """
    rows = "".join(
        "<nonDerivativeTransaction>"
        f"<securityTitle><value>{security}</value></securityTitle>"
        f"<transactionDate><value>{when}</value></transactionDate>"
        f"<transactionCoding><transactionFormType>{form}</transactionFormType>"
        f"<transactionCode>{code}</transactionCode></transactionCoding>"
        f"<transactionAmounts><transactionShares><value>{shares}</value></transactionShares>"
        f"<transactionPricePerShare><value>{price}</value></transactionPricePerShare>"
        "<transactionAcquiredDisposedCode>"
        f"<value>{acquired}</value></transactionAcquiredDisposedCode></transactionAmounts>"
        "<postTransactionAmounts><sharesOwnedFollowingTransaction><value>5000</value>"
        "</sharesOwnedFollowingTransaction></postTransactionAmounts>"
        "<ownershipNature><directOrIndirectOwnership><value>D</value>"
        "</directOrIndirectOwnership></ownershipNature>"
        "</nonDerivativeTransaction>"
        for security, when, code, shares, price, acquired in transactions
    )
    return (
        '<?xml version="1.0"?><ownershipDocument>'
        f"<schemaVersion>X0609</schemaVersion><documentType>{form}</documentType>"
        f"<issuer><issuerCik>{issuer[0]}</issuerCik><issuerName>{issuer[1]}</issuerName></issuer>"
        "<reportingOwner><reportingOwnerId>"
        f"<rptOwnerCik>{owner[0]}</rptOwnerCik><rptOwnerName>{owner[1]}</rptOwnerName>"
        f"</reportingOwnerId><reportingOwnerRelationship>{owner[2]}"
        "</reportingOwnerRelationship></reportingOwner>"
        f"<nonDerivativeTable>{rows}</nonDerivativeTable>"
        "</ownershipDocument>"
    ).encode()


CFO = ("0009000001", "Doe Jane", "<isOfficer>1</isOfficer><officerTitle>CFO</officerTitle>")
DIRECTOR = ("0009000002", "Roe Richard", "<isDirector>1</isDirector>")

# Accession, filing date, form and the ownership XML, newest first.
INSIDER_FILINGS: list[tuple[str, str, str, bytes]] = [
    (
        "0001140361-26-045775",
        "2026-11-25",
        "4",
        ownership_xml(
            form="4",
            owner=CFO,
            transactions=[
                ("Common Stock", "2026-11-21", "M", "1000", "0", "A"),
                ("Common Stock", "2026-11-21", "S", "400", "251.5", "D"),
            ],
        ),
    ),
    (
        "0001140361-26-045700",
        "2026-11-20",
        "4",
        ownership_xml(
            form="4",
            owner=DIRECTOR,
            transactions=[("Common Stock", "2026-11-18", "G", "250", "0", "D")],
        ),
    ),
    (
        "0001140361-26-045701",
        "2026-11-20",
        "4/A",
        ownership_xml(
            form="4/A",
            owner=CFO,
            transactions=[("Common Stock", "2026-11-17", "P", "100", "240", "A")],
        ),
    ),
    (
        "0000320193-26-000090",
        "2026-11-18",
        "4",
        ownership_xml(
            form="4",
            owner=("0000320193", "Apple Inc.", "<isTenPercentOwner>1</isTenPercentOwner>"),
            transactions=[("Common Stock", "2026-11-16", "P", "1000000", "12", "A")],
            issuer=("0009100001", "Example Holdings Corp"),
        ),
    ),
    (
        "0001140361-26-040000",
        "2026-10-01",
        "3",
        ownership_xml(form="3", owner=DIRECTOR, transactions=[]),
    ),
]


def insider_filing_row(accession: str, filed: str, form: str) -> tuple[str, ...]:
    """A filing list row for a Form 3, 4 or 5 whose ownership XML is `form4.xml`."""
    return (accession, filed, filed, form, "", "xslF345X06/form4.xml", f"FORM {form}")


# Apple's filing list with these forms in place of its one Form 4.
APPLE_WITH_INSIDERS = sorted(
    [
        *(
            insider_filing_row(accession, filed, form)
            for accession, filed, form, _ in INSIDER_FILINGS
        ),
        *APPLE_RECENT[1:],
    ],
    key=lambda row: row[1],
    reverse=True,
)
OWNERSHIP_PAGES = {
    f"{ARCHIVE}/{accession.replace('-', '')}/form4.xml": xml
    for accession, _, _, xml in INSIDER_FILINGS
}
