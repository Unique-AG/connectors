"""The XBRL pages of the 10-K in `fake_filings`: its `FilingSummary.xml` and two notes, as the
SEC serves them, wrapper included.
"""

from tests.fake_filings import ARCHIVE

FOLDER = f"{ARCHIVE}/000032019326000026"


def _report(file: str, title: str, category: str) -> str:
    return (
        f"<Report><HtmlFileName>{file}</HtmlFileName><ShortName>{title}</ShortName>"
        f"<MenuCategory>{category}</MenuCategory></Report>"
    )


FILING_SUMMARY = (
    "<?xml version='1.0' encoding='utf-8'?><FilingSummary><MyReports>"
    + _report("R1.htm", "Cover Page", "Cover")
    + _report("R2.htm", "CONSOLIDATED BALANCE SHEETS", "Statements")
    + _report("R3.htm", "Summary of Significant Accounting Policies", "Notes")
    + _report("R4.htm", "Revenue", "Notes")
    + _report("R5.htm", "Leases", "Notes")
    + _report("R6.htm", "Leases (Tables)", "Tables")
    + "</MyReports></FilingSummary>"
).encode()


def note_page(title: str, body: str) -> bytes:
    return (
        "<DOCUMENT>\n<TYPE>XML\n<SEQUENCE>32\n<FILENAME>R5.htm\n<DESCRIPTION>IDEA: XBRL DOCUMENT\n"
        "<TEXT>\n<html><head><title></title><script>function toggle() {}</script></head><body>"
        '<span style="display: none;">v3.26.3</span><table class="report">'
        f"<tr><th>{title}</th><th>12 Months Ended</th></tr>"
        f'<tr><td class="pl">{title}</td><td class="text">{body}</td></tr>'
        "</table></body></html>\n</TEXT>\n</DOCUMENT>"
    ).encode()


LEASE_SENTENCE = "The Company leases retail space and offices under operating leases. "
NOTE_PAGES = {
    f"{FOLDER}/FilingSummary.xml": FILING_SUMMARY,
    f"{FOLDER}/R4.htm": note_page("Revenue", "Net sales by category."),
    f"{FOLDER}/R5.htm": note_page("Leases", LEASE_SENTENCE * 400),
}
