"""Forms 3 and 4 in the SEC's ownership XML, for fictional insiders of Apple, and the filing
list rows that point to them.
"""

from tests.fake_sec import APPLE_RECENT

ARCHIVE = "https://www.sec.gov/Archives/edgar/data/320193"
CFO = ("0009000001", "Doe Jane", "<isOfficer>1</isOfficer><officerTitle>CFO</officerTitle>")
DIRECTOR = ("0009000002", "Roe Richard", "<isDirector>1</isDirector>")
FAMILY_TRUST = ("0009000003", "Roe Family Trust", "<isTenPercentOwner>1</isTenPercentOwner>")


def stock_row(
    when: str,
    code: str,
    shares: str,
    *,
    price: str,
    acquired: str,
    footnotes: tuple[str, ...] = (),
) -> str:
    """A non-derivative transaction, held directly, leaving 5000 shares in that line."""
    return (
        "<nonDerivativeTransaction>"
        "<securityTitle><value>Common Stock</value></securityTitle>"
        f"<transactionDate><value>{when}</value></transactionDate>"
        f"<transactionCoding><transactionCode>{code}</transactionCode></transactionCoding>"
        f"<transactionAmounts><transactionShares><value>{shares}</value></transactionShares>"
        f"<transactionPricePerShare><value>{price}</value>"
        f"{''.join(f'<footnoteId id="{footnote}"/>' for footnote in footnotes)}"
        "</transactionPricePerShare>"
        f"<transactionAcquiredDisposedCode><value>{acquired}</value>"
        "</transactionAcquiredDisposedCode></transactionAmounts>"
        "<postTransactionAmounts><sharesOwnedFollowingTransaction><value>5000</value>"
        "</sharesOwnedFollowingTransaction></postTransactionAmounts>"
        "<ownershipNature><directOrIndirectOwnership><value>D</value>"
        "</directOrIndirectOwnership></ownershipNature>"
        "</nonDerivativeTransaction>"
    )


def option_exercise(when: str, shares: str, exercise_price: str) -> str:
    """A stock option exercised for as many shares, held directly."""
    return (
        "<derivativeTransaction>"
        "<securityTitle><value>Stock Option (right to buy)</value></securityTitle>"
        f"<conversionOrExercisePrice><value>{exercise_price}</value></conversionOrExercisePrice>"
        f"<transactionDate><value>{when}</value></transactionDate>"
        "<transactionCoding><transactionCode>M</transactionCode></transactionCoding>"
        f"<transactionAmounts><transactionShares><value>{shares}</value></transactionShares>"
        "<transactionPricePerShare><value>0</value></transactionPricePerShare>"
        "<transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>"
        "</transactionAmounts>"
        "<underlyingSecurity><underlyingSecurityTitle><value>Common Stock</value>"
        "</underlyingSecurityTitle>"
        f"<underlyingSecurityShares><value>{shares}</value></underlyingSecurityShares>"
        "</underlyingSecurity>"
        "<postTransactionAmounts><sharesOwnedFollowingTransaction><value>0</value>"
        "</sharesOwnedFollowingTransaction></postTransactionAmounts>"
        "<ownershipNature><directOrIndirectOwnership><value>D</value>"
        "</directOrIndirectOwnership></ownershipNature>"
        "</derivativeTransaction>"
    )


TRUST_HOLDING = (
    "<nonDerivativeHolding>"
    "<securityTitle><value>Common Stock</value></securityTitle>"
    "<postTransactionAmounts><sharesOwnedFollowingTransaction><value>90000</value>"
    "</sharesOwnedFollowingTransaction></postTransactionAmounts>"
    "<ownershipNature><directOrIndirectOwnership><value>I</value></directOrIndirectOwnership>"
    "<natureOfOwnership><value>By Trust</value></natureOfOwnership></ownershipNature>"
    "</nonDerivativeHolding>"
)


def ownership_xml(
    *,
    form: str,
    owners: list[tuple[str, str, str]],
    rows: list[str],
    issuer: tuple[str, str] = ("0000320193", "Apple Inc."),
    amends: str | None = None,
    plan: str | None = None,
    footnotes: dict[str, str] | None = None,
    remarks: str | None = None,
) -> bytes:
    """`owners`: CIK, name and the relationship's XML of each. `rows`: transactions and
    holdings, from `stock_row`, `option_exercise` and `TRUST_HOLDING`.
    """
    stock = "".join(row for row in rows if row.startswith("<nonDerivative"))
    derivatives = "".join(row for row in rows if row.startswith("<derivative"))
    return (
        '<?xml version="1.0"?><ownershipDocument>'
        f"<schemaVersion>X0609</schemaVersion><documentType>{form}</documentType>"
        f"{f'<dateOfOriginalSubmission>{amends}</dateOfOriginalSubmission>' if amends else ''}"
        f"<issuer><issuerCik>{issuer[0]}</issuerCik><issuerName>{issuer[1]}</issuerName></issuer>"
        + "".join(
            "<reportingOwner><reportingOwnerId>"
            f"<rptOwnerCik>{cik}</rptOwnerCik><rptOwnerName>{name}</rptOwnerName>"
            f"</reportingOwnerId><reportingOwnerRelationship>{relationship}"
            "</reportingOwnerRelationship></reportingOwner>"
            for cik, name, relationship in owners
        )
        + f"{f'<aff10b5One>{plan}</aff10b5One>' if plan else ''}"
        f"<nonDerivativeTable>{stock}</nonDerivativeTable>"
        f"<derivativeTable>{derivatives}</derivativeTable>"
        "<footnotes>"
        + "".join(
            f'<footnote id="{key}">{text}</footnote>' for key, text in (footnotes or {}).items()
        )
        + "</footnotes>"
        f"{f'<remarks>{remarks}</remarks>' if remarks else ''}"
        "</ownershipDocument>"
    ).encode()


# Accession, filing date, form and the ownership XML, newest first.
INSIDER_FILINGS: list[tuple[str, str, str, bytes]] = [
    (
        "0001140361-26-045775",
        "2026-11-25",
        "4",
        ownership_xml(
            form="4",
            owners=[CFO],
            plan="1",
            rows=[
                stock_row("2026-11-21", "M", "1000", price="0", acquired="A"),
                stock_row("2026-11-21", "S", "400", price="251.5", acquired="D", footnotes=("F1",)),
                option_exercise("2026-11-21", "1000", "112.25"),
                TRUST_HOLDING,
            ],
            footnotes={
                "F1": "A weighted average price; the shares sold at $251.00 to $252.10.",
                "F2": "Held by the reporting person's spouse.",
            },
        ),
    ),
    (
        "0001140361-26-045700",
        "2026-11-20",
        "4",
        ownership_xml(
            form="4",
            owners=[DIRECTOR, FAMILY_TRUST],
            rows=[stock_row("2026-11-18", "G", "250", price="0", acquired="D")],
        ),
    ),
    (
        "0001140361-26-045701",
        "2026-11-20",
        "4/A",
        ownership_xml(
            form="4/A",
            owners=[CFO],
            amends="2026-11-19",
            rows=[stock_row("2026-11-17", "P", "100", price="240", acquired="A")],
            remarks="Filed to correct the number of shares purchased.",
        ),
    ),
    (
        "0000320193-26-000090",
        "2026-11-18",
        "4",
        ownership_xml(
            form="4",
            owners=[("0000320193", "Apple Inc.", "<isTenPercentOwner>1</isTenPercentOwner>")],
            rows=[stock_row("2026-11-16", "P", "1000000", price="12", acquired="A")],
            issuer=("0009100001", "Example Holdings Corp"),
        ),
    ),
    (
        "0001140361-26-040000",
        "2026-10-01",
        "3",
        ownership_xml(form="3", owners=[DIRECTOR], rows=[]),
    ),
]


def insider_filing_row(accession: str, filed: str, form: str) -> tuple[str, ...]:
    """A filing list row for a Form 3, 4 or 5 whose ownership XML is `form4.xml`."""
    return (accession, filed, filed, form, "", "xslF345X06/form4.xml", f"FORM {form}")


def ownership_url(accession: str) -> str:
    return f"{ARCHIVE}/{accession.replace('-', '')}/form4.xml"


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
OWNERSHIP_PAGES = {ownership_url(accession): xml for accession, _, _, xml in INSIDER_FILINGS}
