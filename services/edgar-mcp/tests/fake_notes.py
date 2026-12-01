"""The XBRL pages of the 10-K in `fake_filings`: its `FilingSummary.xml` and two notes, as the
SEC serves them, wrapper included.
"""

from tests.fake_filings import ARCHIVE

FOLDER = f"{ARCHIVE}/000032019326000026"


_APPLE_ROLE = "http://www.apple.com/role"
_SEC_ROLE = "http://xbrl.sec.gov/ecd/role"


def _report(file: str, title: str, category: str, *, role: str = "", parent_role: str = "") -> str:
    parent = f"<ParentRole>{parent_role}</ParentRole>" if parent_role else ""
    return (
        f"<Report><HtmlFileName>{file}</HtmlFileName><ShortName>{title}</ShortName>"
        f"<MenuCategory>{category}</MenuCategory>"
        f"<Role>{role or _APPLE_ROLE + '/' + title.replace(' ', '')}</Role>{parent}</Report>"
    )


# The SEC's own disclosures come first, as in Microsoft's, and last, as in most filings.
FILING_SUMMARY = (
    "<?xml version='1.0' encoding='utf-8'?><FilingSummary><MyReports>"
    + _report("R1.htm", "Cover Page", "Cover")
    + _report("R2.htm", "CONSOLIDATED BALANCE SHEETS", "Statements")
    + _report("R3.htm", "Pay vs Performance Disclosure", "Notes", role=f"{_SEC_ROLE}/PvpDisclosure")
    + _report("R4.htm", "Cybersecurity Risk Management, Strategy and Governance", "Notes")
    + _report("R5.htm", "Summary of Significant Accounting Policies", "Notes")
    + _report("R6.htm", "Revenue", "Notes")
    + _report("R7.htm", "Leases", "Notes")
    + _report("R8.htm", "Leases, Maturities", "Notes", parent_role=f"{_APPLE_ROLE}/Leases")
    + _report(
        "R9.htm",
        "Insider Trading Arrangements",
        "Notes",
        role=f"{_SEC_ROLE}/InsiderTradingArrangements",
    )
    + _report("R10.htm", "Leases (Tables)", "Tables")
    + "</MyReports></FilingSummary>"
).encode()


def _uncategorized(file: str, long_name: str) -> str:
    title = long_name.split(" - ", 2)[-1]
    return (
        f"<Report><HtmlFileName>{file}</HtmlFileName><LongName>{long_name}</LongName>"
        f"<ShortName>{title}</ShortName></Report>"
    )


# As the SEC wrote it from 2011 to about 2015: no category, the kind only in the long name.
UNCATEGORIZED_FILING_SUMMARY = (
    "<?xml version='1.0' encoding='utf-8'?><FilingSummary><MyReports>"
    + _uncategorized("R1.htm", "0001 - Document - Document and Entity Information")
    + _uncategorized("R2.htm", "1001 - Statement - CONSOLIDATED BALANCE SHEETS")
    + _uncategorized("R3.htm", "108 - Disclosure - Summary of Significant Accounting Policies")
    + _uncategorized("R4.htm", "109 - Disclosure - Income Taxes")
    + _uncategorized("R5.htm", "117 - Disclosure - Income Taxes (Policies)")
    + _uncategorized("R6.htm", "118 - Disclosure - Income Taxes (Tables)")
    + _uncategorized("R7.htm", "141 - Disclosure - Provision for Income Taxes (Detail)")
    + "</MyReports></FilingSummary>"
).encode()


def note_page(title: str, body: str) -> bytes:
    return (
        "<DOCUMENT>\n<TYPE>XML\n<SEQUENCE>32\n<FILENAME>R7.htm\n<DESCRIPTION>IDEA: XBRL DOCUMENT\n"
        "<TEXT>\n<html><head><title></title><script>function toggle() {}</script></head><body>"
        '<span style="display: none;">v3.26.3</span><table class="report">'
        f"<tr><th>{title}</th><th>12 Months Ended</th></tr>"
        f'<tr><td class="pl">{title}</td><td class="text">{body}</td></tr>'
        "</table></body></html>\n</TEXT>\n</DOCUMENT>"
    ).encode()


LEASE_SENTENCE = "The Company leases retail space and offices under operating leases. "
NOTE_PAGES = {
    f"{FOLDER}/FilingSummary.xml": FILING_SUMMARY,
    f"{FOLDER}/R6.htm": note_page("Revenue", "Net sales by category."),
    f"{FOLDER}/R7.htm": note_page("Leases", LEASE_SENTENCE * 400),
}
