"""Form 13F-HR as the SEC stores it since 2013: `primary_doc.xml`, the cover and summary, and the
information table, one row per holding, in its own XML document. Tags are matched by local name,
since filers write the same schema with and without namespace prefixes.
"""

from datetime import date
from datetime import datetime
import re
from xml.etree.ElementTree import Element
from xml.etree.ElementTree import fromstring
from xml.etree.ElementTree import ParseError

from pydantic import BaseModel

# The information table's root element, near the start of the document.
_TABLE_ROOT = re.compile(rb"<(?:[\w.-]+:)?informationTable[\s>]")
_TABLE_ROOT_WITHIN = 64 * 1024


class ThirteenFCover(BaseModel):
    manager: str
    # The quarter's last day.
    period: date
    # `13F HOLDINGS REPORT`, `13F COMBINATION REPORT` or `13F NOTICE`.
    report_type: str | None
    # `RESTATEMENT` or `NEW HOLDINGS` for an amendment, else None.
    amendment_type: str | None
    # The managers that report part of this manager's holdings, for a combination report.
    reporting_managers: list[str]
    # The summary page's row count and total value, in the table's units.
    entries: int | None
    total_value: int | None
    # The manager left out holdings it asked the SEC to keep confidential.
    confidential_omitted: bool


class ThirteenFHolding(BaseModel):
    issuer: str
    title_of_class: str
    cusip: str
    # In dollars since 2023-01-03, in thousands before.
    value: int
    amount: int
    # `SH` for shares, `PRN` for a principal amount.
    amount_type: str
    put_call: str | None
    discretion: str
    other_managers: str | None
    voting_sole: int
    voting_shared: int
    voting_none: int


def parse_cover(raw: bytes) -> ThirteenFCover:
    """Raises ValueError for a document that is not a 13F `primary_doc.xml`."""
    root = _root(raw)
    cover = _child(root, "coverPage", "formData")
    period = _text(cover, "reportCalendarOrQuarter")
    if cover is None or period is None:
        raise ValueError("not a 13F cover page")
    summary = _child(root, "summaryPage", "formData")
    is_amendment = (_text(cover, "isAmendment") or "").lower() == "true"
    others = _child(cover, "otherManagersInfo")
    reporting: list[Element] = list(others) if others is not None else []
    return ThirteenFCover(
        manager=_text(_child(cover, "filingManager"), "name") or "",
        period=datetime.strptime(period, "%m-%d-%Y").date(),
        report_type=_text(cover, "reportType"),
        amendment_type=_text(_child(cover, "amendmentInfo"), "amendmentType")
        if is_amendment
        else None,
        reporting_managers=[
            name
            for manager in reporting
            if _local(manager.tag) == "otherManager" and (name := _text(manager, "name"))
        ],
        entries=_int(_text(summary, "tableEntryTotal")),
        total_value=_int(_text(summary, "tableValueTotal")),
        confidential_omitted=(_text(summary, "isConfidentialOmitted") or "").lower() == "true",
    )


def looks_like_information_table(raw: bytes) -> bool:
    """A cheap check, for a body too large to parse on the event loop."""
    return _TABLE_ROOT.search(raw, 0, _TABLE_ROOT_WITHIN) is not None


def parse_information_table(raw: bytes) -> list[ThirteenFHolding]:
    """Every row, in the filer's order. Raises ValueError for a document that is not one."""
    root = _root(raw)
    if _local(root.tag) != "informationTable":
        raise ValueError("not a 13F information table")
    return [_holding(row) for row in root if _local(row.tag) == "infoTable"]


def _holding(row: Element) -> ThirteenFHolding:
    amount = _child(row, "shrsOrPrnAmt")
    voting = _child(row, "votingAuthority")
    return ThirteenFHolding(
        issuer=_text(row, "nameOfIssuer") or "",
        title_of_class=_text(row, "titleOfClass") or "",
        cusip=_text(row, "cusip") or "",
        value=_int(_text(row, "value")) or 0,
        amount=_int(_text(amount, "sshPrnamt")) or 0,
        amount_type=_text(amount, "sshPrnamtType") or "SH",
        put_call=_text(row, "putCall"),
        discretion=_text(row, "investmentDiscretion") or "",
        other_managers=_text(row, "otherManager"),
        voting_sole=_int(_text(voting, "Sole")) or 0,
        voting_shared=_int(_text(voting, "Shared")) or 0,
        voting_none=_int(_text(voting, "None")) or 0,
    )


def _root(raw: bytes) -> Element:
    # The standard parser fetches no external entity, and expat 2.4+ refuses entity bombs.
    try:
        return fromstring(raw)
    except ParseError as error:
        raise ValueError("not XML") from error


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _child(parent: Element | None, name: str, via: str | None = None) -> Element | None:
    """`parent`'s child `name`, or its grandchild through `via` when there is one."""
    if parent is None:
        return None
    holder = _child(parent, via) if via is not None else None
    return next(
        (child for child in (parent if holder is None else holder) if _local(child.tag) == name),
        None,
    )


def _text(parent: Element | None, name: str) -> str | None:
    child = _child(parent, name)
    text = (child.text or "").strip() if child is not None else ""
    return text or None


def _int(text: str | None) -> int | None:
    # A few filers write `1234.0` or `1,234`.
    return round(float(text.replace(",", ""))) if text else None
