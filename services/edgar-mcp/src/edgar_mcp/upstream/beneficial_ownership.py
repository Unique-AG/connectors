"""A Schedule 13D or 13G in the SEC's structured format, `primary_doc.xml`."""

from datetime import date
from datetime import datetime
from xml.etree.ElementTree import Element
from xml.etree.ElementTree import fromstring
from xml.etree.ElementTree import ParseError

from pydantic import BaseModel

# Both schedules' namespaces start with it: `.../schedule13D` and `.../schedule13g`.
SCHEDULE_NAMESPACE = b"http://www.sec.gov/edgar/schedule13"
# Paths with `{*}`, any namespace: each schedule has its own.
_PERSONS = {
    "13G": (
        ".//{*}coverPageHeaderReportingPersonDetails",
        "{*}reportingPersonName",
        None,
        "{*}reportingPersonBeneficiallyOwnedAggregateNumberOfShares",
        "{*}classPercent",
    ),
    "13D": (
        ".//{*}reportingPersons/{*}reportingPersonInfo",
        "{*}reportingPersonName",
        "{*}reportingPersonCIK",
        "{*}aggregateAmountOwned",
        "{*}percentOfClass",
    ),
}


class ReportingPerson(BaseModel):
    name: str
    # Given by a Schedule 13D only.
    cik: int | None
    shares: float | None
    percent_of_class: float | None


class BeneficialOwnershipReport(BaseModel):
    form: str
    # The account that filed it, usually the holder's own.
    filer_cik: int | None
    issuer_cik: int | None
    security: str | None
    event_date: date | None
    persons: list[ReportingPerson]
    # A Schedule 13G's Item 4, the group's total, when it is a number rather than text.
    total_shares: float | None
    total_percent: float | None


def parse_beneficial_ownership(raw: bytes) -> BeneficialOwnershipReport:
    """Raises ValueError for a document that is not a structured Schedule 13D or 13G."""
    try:
        root = fromstring(raw)
    except ParseError as error:
        raise ValueError("not XML") from error
    form = _text(root, ".//{*}headerData/{*}submissionType") or ""
    schedule = "13D" if "13D" in form else "13G" if "13G" in form else None
    if schedule is None:
        raise ValueError("not a Schedule 13D or 13G")
    rows, name, cik, shares, percent = _PERSONS[schedule]
    return BeneficialOwnershipReport(
        form=form,
        filer_cik=_int(_text(root, ".//{*}filerCredentials/{*}cik")),
        issuer_cik=_int(
            _text(root, ".//{*}issuerInfo/{*}issuerCik")
            or _text(root, ".//{*}issuerInfo/{*}issuerCIK")
        ),
        security=_text(root, ".//{*}coverPageHeader/{*}securitiesClassTitle"),
        event_date=_date(
            _text(root, ".//{*}coverPageHeader/{*}eventDateRequiresFilingThisStatement")
            or _text(root, ".//{*}coverPageHeader/{*}dateOfEvent")
        ),
        persons=[
            ReportingPerson(
                name=_text(row, name) or "",
                cik=_int(_text(row, cik)) if cik else None,
                shares=_number(_text(row, shares)),
                percent_of_class=_number(_text(row, percent)),
            )
            for row in root.iterfind(rows)
        ],
        total_shares=_number(_text(root, ".//{*}item4/{*}amountBeneficiallyOwned")),
        total_percent=_number(_text(root, ".//{*}item4/{*}classPercent")),
    )


def _text(element: Element, path: str) -> str | None:
    found = element.find(path)
    if found is None or found.text is None:
        return None
    return found.text.strip() or None


def _int(text: str | None) -> int | None:
    return int(text) if text and text.isdigit() else None


def _number(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        return float(text.replace(",", "").removesuffix("%"))
    except ValueError:
        return None


def _date(text: str | None) -> date | None:
    """The schedules write dates as `MM/DD/YYYY`."""
    if text is None:
        return None
    try:
        return datetime.strptime(text, "%m/%d/%Y").date()
    except ValueError:
        return None
