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
    name: str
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
    code: str
    shares: float | None
    price: float | None
    # True for A (acquired), False for D (disposed), None when the filing gives neither.
    acquired: bool | None
    owned_after: float | None
    # True for D (direct), False for I (indirect, such as through a trust).
    direct: bool | None


class OwnershipDocument(BaseModel):
    form: str
    issuer_cik: int
    issuer_name: str
    owners: list[ReportingOwner]
    transactions: list[OwnershipTransaction]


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
    return OwnershipDocument(
        form=_text(root, "documentType") or "",
        issuer_cik=int(issuer_cik),
        issuer_name=_text(root, "issuer/issuerName") or "",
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
    )


def _owner(owner: Element) -> ReportingOwner:
    cik = _text(owner, "reportingOwnerId/rptOwnerCik") or "0"
    return ReportingOwner(
        cik=int(cik) if cik.isdigit() else 0,
        name=_text(owner, "reportingOwnerId/rptOwnerName") or "",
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
        code=_text(row, "transactionCoding/transactionCode") or "",
        shares=_number(row, "transactionAmounts/transactionShares/value"),
        price=_number(row, "transactionAmounts/transactionPricePerShare/value"),
        acquired={"A": True, "D": False}.get(acquired or ""),
        owned_after=_number(row, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"),
        direct={"D": True, "I": False}.get(direct or ""),
    )


def _text(element: Element, path: str) -> str | None:
    found = element.find(path)
    if found is None or found.text is None:
        return None
    return found.text.strip() or None


def _flag(element: Element, path: str) -> bool:
    return (_text(element, path) or "").lower() in {"1", "true"}


def _number(element: Element, path: str) -> float | None:
    text = _text(element, path)
    if text is None:
        return None
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None
