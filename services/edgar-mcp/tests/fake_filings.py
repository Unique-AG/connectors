"""Filing index pages and documents in the SEC's shapes, small: a 10-K with a table of contents
and page headers that repeat its Items, an 8-K with its press release, and a 10-Q.
"""

ARCHIVE = "https://www.sec.gov/Archives/edgar/data/320193"
TEN_K = "0000320193-26-000026"
EIGHT_K = "0000320193-26-000024"
TEN_Q = "0000320193-26-000020"
SCHEDULE_13G = "0001999999-26-000003"
TEN_K_WITH_ANNUAL_REPORT = "0000320193-26-000030"
RISK_SENTENCE = "Supply chain disruptions in Asia could affect the Company's results. "


APPLE_FILER = [("Apple Inc.", "Filer", "0000320193")]


def index_page(
    *,
    form: str,
    filed: str,
    period: str,
    items: str,
    rows: list[tuple[str, str, str]],
    filers: list[tuple[str, str, str]] = APPLE_FILER,
) -> bytes:
    """`rows`: file, type and description of each document; `filers`: name, role and CIK."""
    table = "".join(
        f'<tr><td scope="row">{number}</td><td scope="row">{description}</td>'
        f'<td scope="row"><a href="/Archives/edgar/data/320193/x/{file}">{file}</a></td>'
        f'<td scope="row">{kind}</td><td scope="row">{1000 + number}</td></tr>'
        for number, (file, kind, description) in enumerate(rows, start=1)
    )
    return (
        f'<html><body><div id="formName"><strong>Form {form}</strong> - Report</div>'
        f'<div class="infoHead">Filing Date</div><div class="info">{filed}</div>'
        f'<div class="infoHead">Period of Report</div><div class="info">{period}</div>'
        f'<div class="infoHead">Items</div><div class="info">{items}</div>'
        + "".join(
            f'<span class="companyName">{name} ({role}) CIK: <a href="#">{cik} (see all '
            "company filings)</a></span>"
            for name, role, cik in filers
        )
        + f'<table class="tableFile" summary="Document Format Files"><tr><th>Seq</th></tr>{table}'
        "</table></body></html>"
    ).encode()


def _item(code: str, title: str, body: str, *, anchor: str = "") -> str:
    target = f' id="{anchor}"' if anchor else ""
    return f"<p{target}>Item {code}. {title}</p><p>{body}</p>"


TEN_K_DOCUMENT = (
    "<html><body>"
    '<div style="display:none"><ix:header>hidden XBRL header</ix:header></div>'
    "<p>PART I</p><p>Item 1.</p><p>Business</p>"
    '<p><a href="#risk">Item 1A.</a></p><p>Risk Factors</p>'
    "<p>Item 1B.</p><p>Unresolved Staff Comments</p><p>PART II</p><p>Item 7.</p><p>MD&amp;A</p>"
    "<p>PART I</p>"
    + _item("1", "Business", "The Company designs smartphones. " * 20)
    + _item("1A", "Risk Factors", RISK_SENTENCE * 400, anchor="risk")
    + "<p>Apple Inc. | 2026 Form 10-K | 12</p><p>Item 1A.</p>"
    + f"<p>{RISK_SENTENCE * 20}</p>"
    + _item("1B", "Unresolved Staff Comments", "None.")
    + "<p>PART II</p>"
    + _item(
        "7",
        "Management's Discussion and Analysis",
        "Net sales rose in every region. " * 30
        + "Management’s outlook for noninterest income held.",
    )
    + "</body></html>"
).encode()
EIGHT_K_DOCUMENT = (
    "<html><body>"
    + _item("2.02", "Results of Operations and Financial Condition", "Apple reported results.")
    + _item("9.01", "Financial Statements and Exhibits", "Exhibit 99.1, press release.")
    + "</body></html>"
).encode()
PRESS_RELEASE = b"<html><body><p>Apple reports fourth quarter results</p></body></html>"
TEN_Q_DOCUMENT = (
    "<html><body><p>PART I</p>"
    + _item("2", "Management's Discussion and Analysis", "Quarterly sales grew. " * 30)
    + "<p>PART II</p>"
    + _item("1A", "Risk Factors", "No material changes. " * 30)
    + "</body></html>"
).encode()

FILING_PAGES: dict[str, bytes] = {
    f"{ARCHIVE}/000032019326000026/{TEN_K}-index.htm": index_page(
        form="10-K",
        filed="2026-11-03",
        period="2026-09-26",
        items="",
        rows=[
            ("aapl-20260926.htm", "10-K", "10-K"),
            ("a10-kexhibit21109262026.htm", "EX-21.1", "EX-21.1"),
            ("a10-kexhibit21109262026.htm", "EX-21.1", "EX-21.1"),
            ("a10-kexhibit99.pdf", "EX-99.2", "EX-99.2"),
            ("aapl-20260926_g1.jpg", "GRAPHIC", ""),
            ("aapl-20260926_lab.xml", "EX-101.LAB", "XBRL LABEL LINKBASE"),
        ],
    ),
    f"{ARCHIVE}/000032019326000026/aapl-20260926.htm": TEN_K_DOCUMENT,
    f"{ARCHIVE}/000032019326000026/a10-kexhibit21109262026.htm": (
        b"<html><body><p>Subsidiaries of Apple Inc.</p><p>Apple Operations International "
        b"Limited, Ireland</p></body></html>"
    ),
    f"{ARCHIVE}/000032019326000024/{EIGHT_K}-index.htm": index_page(
        form="8-K",
        filed="2026-11-02",
        period="2026-11-02",
        items="Item 2.02: Results of Operations<br />Item 9.01: Financial Statements",
        rows=[
            ("aapl-20261102.htm", "8-K", "8-K"),
            ("a8-kex991.htm", "EX-99.1", "EX-99.1"),
        ],
    ),
    f"{ARCHIVE}/000032019326000024/aapl-20261102.htm": EIGHT_K_DOCUMENT,
    f"{ARCHIVE}/000032019326000024/a8-kex991.htm": PRESS_RELEASE,
    f"{ARCHIVE}/000032019326000020/{TEN_Q}-index.htm": index_page(
        form="10-Q",
        filed="2026-07-31",
        period="2026-06-27",
        items="",
        rows=[("aapl-20260627.htm", "10-Q", "10-Q")],
    ),
    f"{ARCHIVE}/000032019326000020/aapl-20260627.htm": TEN_Q_DOCUMENT,
    f"{ARCHIVE}/000032019326000030/{TEN_K_WITH_ANNUAL_REPORT}-index.htm": index_page(
        form="10-K",
        filed="2026-02-20",
        period="2025-12-31",
        items="",
        rows=[("bank-10k.htm", "10-K", "10-K"), ("ex13.htm", "EX-13", "Annual Report")],
    ),
    f"{ARCHIVE}/000032019326000030/bank-10k.htm": (
        "<html><body>"
        + _item("1", "Business", "The Company takes deposits and makes loans. " * 20)
        + _item(
            "7",
            "Management's Discussion and Analysis",
            "Information in response to this Item 7 can be found in the 2025 Annual Report on "
            "pages 22 to 59. That information is incorporated into this report by reference.",
        )
        + "</body></html>"
    ).encode(),
    f"{ARCHIVE}/000199999926000003/{SCHEDULE_13G}-index.htm": index_page(
        form="SCHEDULE 13G",
        filed="2026-05-14",
        period="2026-03-31",
        items="",
        rows=[("primary_doc.xml", "SCHEDULE 13G", "")],
        filers=[
            ("Orchard Holdings LLC", "Filed by", "0001999999"),
            ("Apple Inc.", "Subject", "0000320193"),
        ],
    ),
    f"{ARCHIVE}/000199999926000003/primary_doc.xml": (
        b"<edgarSubmission><issuerName>Apple Inc.</issuerName></edgarSubmission>"
    ),
}
