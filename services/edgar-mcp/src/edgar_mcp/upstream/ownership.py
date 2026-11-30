"""An insider's Form 3, 4 or 5 as the SEC stores it: the ownership XML each such filing carries,
`ownershipDocument`, with its issuer, its reporting owners and their transactions.

Parsed with the standard library: Python's expat refuses entity expansion bombs, and
ElementTree never fetches an external entity.
"""

from datetime import date
from xml.etree.ElementTree import Element
from xml.etree.ElementTree import fromstring
from xml.etree.ElementTree import ParseError

from pydantic import BaseModel

# Cheap enough to check on the event loop, on every cache hit; the full parse runs elsewhere.
ROOT_TAG = b"<ownershipDocument"


class ReportingOwner(BaseModel):
    cik: int
    name: str | None
    is_director: bool
    is_officer: bool
    is_ten_percent_owner: bool
    is_other: bool
    officer_title: str | None
    other_text: str | None


class OwnershipTransaction(BaseModel):
    security: str
    # A derivative, such as an option or a restricted stock unit, rather than the stock itself.
    derivative: bool
    date: date | None
    code: str | None
    shares: float | None
    price: float | None
    exercise_price: float | None
    underlying_shares: float | None
    # True for A (acquired), False for D (disposed), None when the filing gives neither.
    acquired: bool | None
    owned_after: float | None
    # True for D (direct), False for I (indirect, such as through a trust).
    direct: bool | None
    ownership_nature: str | None
    footnote_ids: list[str]


class OwnershipDocument(BaseModel):
    issuer_cik: int
    # On an amendment: the filing date of the form it amends.
    original_filed: date | None
    # The form's Rule 10b5-1 box; None on forms from before it had one (April 2023).
    under_10b5_1_plan: bool | None
    owners: list[ReportingOwner]
    transactions: list[OwnershipTransaction]
    # Positions reported without a transaction, such as shares a trust holds.
    holdings: int
    footnotes: dict[str, str]
    remarks: str | None


def parse_ownership(raw: bytes) -> OwnershipDocument:
    """The ownership document in `raw`; ValueError when it is not one."""
    try:
        root = fromstring(raw)
    except ParseError as error:
        raise ValueError("not XML") from error
    if root.tag != "ownershipDocument":
        raise ValueError("not an ownership document")
    issuer_cik = _text(root, "issuer/issuerCik")
    if issuer_cik is None or not issuer_cik.isdigit():
        raise ValueError("an ownership document without its issuer")
    original_filed = _text(root, "dateOfOriginalSubmission")
    plan = _text(root, "aff10b5One")
    return OwnershipDocument(
        issuer_cik=int(issuer_cik),
        original_filed=date.fromisoformat(original_filed[:10]) if original_filed else None,
        under_10b5_1_plan=None if plan is None else _is_true(plan),
        owners=[_owner(owner) for owner in root.iterfind("reportingOwner")],
        transactions=[
            *(
                _transaction(row, derivative=False)
                for row in root.iterfind(".//nonDerivativeTransaction")
            ),
            *(
                _transaction(row, derivative=True)
                for row in root.iterfind(".//derivativeTransaction")
            ),
        ],
        holdings=sum(
            1 for row in root.iter() if row.tag in {"nonDerivativeHolding", "derivativeHolding"}
        ),
        footnotes={
            footnote.attrib["id"]: _optional_text(footnote) or ""
            for footnote in root.iterfind("footnotes/footnote")
            if "id" in footnote.attrib
        },
        remarks=_optional_text(root.find("remarks")),
    )


def _owner(owner: Element) -> ReportingOwner:
    cik = _text(owner, "reportingOwnerId/rptOwnerCik")
    # The schema requires it; without it the owner cannot be named.
    if cik is None or not cik.isdigit():
        raise ValueError("a reporting owner without a CIK")
    return ReportingOwner(
        cik=int(cik),
        name=_text(owner, "reportingOwnerId/rptOwnerName"),
        is_director=_flag(owner, "reportingOwnerRelationship/isDirector"),
        is_officer=_flag(owner, "reportingOwnerRelationship/isOfficer"),
        is_ten_percent_owner=_flag(owner, "reportingOwnerRelationship/isTenPercentOwner"),
        is_other=_flag(owner, "reportingOwnerRelationship/isOther"),
        officer_title=_text(owner, "reportingOwnerRelationship/officerTitle"),
        other_text=_text(owner, "reportingOwnerRelationship/otherText"),
    )


def _transaction(row: Element, *, derivative: bool) -> OwnershipTransaction:
    acquired = _text(row, "transactionAmounts/transactionAcquiredDisposedCode/value")
    direct = _text(row, "ownershipNature/directOrIndirectOwnership/value")
    when = _text(row, "transactionDate/value")
    return OwnershipTransaction(
        security=_text(row, "securityTitle/value") or "",
        derivative=derivative,
        date=date.fromisoformat(when[:10]) if when else None,
        code=_text(row, "transactionCoding/transactionCode"),
        shares=_number(row, "transactionAmounts/transactionShares/value"),
        price=_number(row, "transactionAmounts/transactionPricePerShare/value"),
        exercise_price=_number(row, "conversionOrExercisePrice/value"),
        underlying_shares=_number(row, "underlyingSecurity/underlyingSecurityShares/value"),
        acquired={"A": True, "D": False}.get(acquired or ""),
        owned_after=_number(row, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"),
        direct={"D": True, "I": False}.get(direct or ""),
        ownership_nature=_text(row, "ownershipNature/natureOfOwnership/value"),
        footnote_ids=list(
            dict.fromkeys(
                footnote.attrib["id"]
                for footnote in row.iter("footnoteId")
                if "id" in footnote.attrib
            )
        ),
    )


def _text(element: Element, path: str) -> str | None:
    found = element.find(path)
    if found is None or found.text is None:
        return None
    return found.text.strip() or None


def _optional_text(element: Element | None) -> str | None:
    """All the text in `element`, its whitespace collapsed; None when there is none."""
    if element is None:
        return None
    return " ".join("".join(element.itertext()).split()) or None


def _flag(element: Element, path: str) -> bool:
    return _is_true(_text(element, path) or "")


def _is_true(text: str) -> bool:
    return text.lower() in {"1", "true"}


def _number(element: Element, path: str) -> float | None:
    text = _text(element, path)
    if text is None:
        return None
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None
