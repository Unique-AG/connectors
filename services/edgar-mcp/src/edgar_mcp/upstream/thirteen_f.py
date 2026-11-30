"""Form 13F-HR's cover and information table, as the SEC stores them since 2013."""

from datetime import date
from datetime import datetime
import re
from xml.etree.ElementTree import Element

from pydantic import BaseModel

from edgar_mcp.upstream.xml_document import child
from edgar_mcp.upstream.xml_document import local_name
from edgar_mcp.upstream.xml_document import text_of
from edgar_mcp.upstream.xml_document import xml_root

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
    root = xml_root(raw)
    cover = child(root, "coverPage", "formData")
    period = text_of(cover, "reportCalendarOrQuarter")
    if cover is None or period is None:
        raise ValueError("not a 13F cover page")
    summary = child(root, "summaryPage", "formData")
    is_amendment = (text_of(cover, "isAmendment") or "").lower() == "true"
    others = child(cover, "otherManagersInfo")
    reporting: list[Element] = list(others) if others is not None else []
    return ThirteenFCover(
        manager=text_of(child(cover, "filingManager"), "name") or "",
        period=datetime.strptime(period, "%m-%d-%Y").date(),
        report_type=text_of(cover, "reportType"),
        amendment_type=text_of(child(cover, "amendmentInfo"), "amendmentType")
        if is_amendment
        else None,
        reporting_managers=[
            name
            for manager in reporting
            if local_name(manager.tag) == "otherManager" and (name := text_of(manager, "name"))
        ],
        entries=_int(text_of(summary, "tableEntryTotal")),
        total_value=_int(text_of(summary, "tableValueTotal")),
        confidential_omitted=(text_of(summary, "isConfidentialOmitted") or "").lower() == "true",
    )


def looks_like_information_table(raw: bytes) -> bool:
    """A cheap check, for a body too large to parse on the event loop."""
    return _TABLE_ROOT.search(raw, 0, _TABLE_ROOT_WITHIN) is not None


def parse_information_table(raw: bytes) -> list[ThirteenFHolding]:
    """Every row, in the filer's order. Raises ValueError for a document that is not one."""
    root = xml_root(raw)
    if local_name(root.tag) != "informationTable":
        raise ValueError("not a 13F information table")
    return [_holding(row) for row in root if local_name(row.tag) == "infoTable"]


def _holding(row: Element) -> ThirteenFHolding:
    amount = child(row, "shrsOrPrnAmt")
    voting = child(row, "votingAuthority")
    return ThirteenFHolding(
        issuer=text_of(row, "nameOfIssuer") or "",
        title_of_class=text_of(row, "titleOfClass") or "",
        cusip=text_of(row, "cusip") or "",
        value=_int(text_of(row, "value")) or 0,
        amount=_int(text_of(amount, "sshPrnamt")) or 0,
        amount_type=text_of(amount, "sshPrnamtType") or "SH",
        put_call=text_of(row, "putCall"),
        discretion=text_of(row, "investmentDiscretion") or "",
        other_managers=text_of(row, "otherManager"),
        voting_sole=_int(text_of(voting, "Sole")) or 0,
        voting_shared=_int(text_of(voting, "Shared")) or 0,
        voting_none=_int(text_of(voting, "None")) or 0,
    )


def _int(text: str | None) -> int | None:
    # A few filers write `1234.0` or `1,234`.
    return round(float(text.replace(",", ""))) if text else None
