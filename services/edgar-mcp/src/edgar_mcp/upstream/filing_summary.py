"""A filing's `FilingSummary.xml`: the pages, `R{n}.htm`, the SEC renders from its XBRL, one
per statement, note, policy and table. Only filings with XBRL financial statements have one.

Parsed with the standard library, as `upstream.ownership` explains.
"""

from xml.etree.ElementTree import fromstring
from xml.etree.ElementTree import ParseError

from pydantic import BaseModel


class FilingReport(BaseModel):
    file: str
    title: str
    # `Cover`, `Statements`, `Notes`, `Policies`, `Tables` or `Details`; empty before about 2016.
    category: str
    # Its place, kind and title, such as `2105100 - Disclosure - Leases`.
    long_name: str
    # The XBRL role it renders, such as `http://www.apple.com/role/Leases`.
    role: str
    # Set when it renders a part of another report.
    parent_role: str | None


def parse_filing_summary(raw: bytes) -> list[FilingReport]:
    """The reports in the order the SEC lists them. Raises ValueError for anything else."""
    try:
        root = fromstring(raw)
    except ParseError as error:
        raise ValueError("not XML") from error
    if root.tag != "FilingSummary":
        raise ValueError("not a filing summary")
    return [
        FilingReport(
            file=file,
            title=(report.findtext("ShortName") or "").strip(),
            category=(report.findtext("MenuCategory") or "").strip(),
            long_name=(report.findtext("LongName") or "").strip(),
            role=(report.findtext("Role") or "").strip(),
            parent_role=(report.findtext("ParentRole") or "").strip() or None,
        )
        for report in root.iterfind("MyReports/Report")
        if (file := (report.findtext("HtmlFileName") or "").strip())
    ]
