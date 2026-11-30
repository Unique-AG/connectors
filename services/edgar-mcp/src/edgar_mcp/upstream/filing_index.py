"""A filing's index page on sec.gov, `{accession}-index.htm`: its form, dates and 8-K items, and
every document with the SEC's type for it, such as `EX-99.1`. `index.json` lists the files
without their types, so this page is the one request that has both.
"""

from datetime import date
import re

from pydantic import BaseModel
from selectolax.lexbor import LexborHTMLParser
from selectolax.lexbor import LexborNode

_FORM = re.compile(r"Form\s+(\S+)")
_ITEM = re.compile(r"Item\s+(\d+\.\d+)")
_CIK = re.compile(r"CIK:\s*(\d{1,10})")


class FilingDocument(BaseModel):
    file: str
    type: str
    description: str | None
    size_bytes: int | None


class FilingIndex(BaseModel):
    # The first filer the page names, e.g. `Apple Inc.`.
    company: str
    # Every filer's CIK: the company, and for some forms its insiders or a subject company.
    filer_ciks: list[int]
    form: str
    filed: date
    period: date | None
    items: list[str]
    documents: list[FilingDocument]


def parse_filing_index(raw: bytes) -> FilingIndex:
    """Raises ValueError for a page that is not a filing index."""
    tree = LexborHTMLParser(raw)
    form_name = tree.css_first("#formName")
    form = _FORM.search(form_name.text() if form_name else "")
    if form is None:
        raise ValueError("not a filing index page")
    info: dict[str, str] = {}
    for head in tree.css(".infoHead"):
        value = head.next
        while value is not None and value.tag != "div":
            value = value.next
        if value is not None:
            info[head.text(strip=True)] = value.html or ""
    filed = info.get("Filing Date")
    if filed is None:
        raise ValueError("a filing index page without its filing date")
    period = info.get("Period of Report")
    filers = [filer.text(strip=True) for filer in tree.css(".companyName")]
    return FilingIndex(
        company=filers[0].split(" (", 1)[0].strip() if filers else "",
        filer_ciks=[int(match.group(1)) for filer in filers for match in _CIK.finditer(filer)],
        form=form.group(1),
        filed=date.fromisoformat(_text(filed)),
        period=date.fromisoformat(_text(period)) if period else None,
        items=_ITEM.findall(info.get("Items", "")),
        documents=[document for table in tree.css("table.tableFile") for document in _rows(table)],
    )


def _rows(table: LexborNode) -> list[FilingDocument]:
    documents: list[FilingDocument] = []
    for row in table.css("tr"):
        cells = [cell.text(strip=True) for cell in row.css("td")]
        links = row.css("td a")
        if len(cells) < 5 or not links:
            continue
        file = (links[0].attributes.get("href") or "").rsplit("/", 1)[-1]
        if not file:
            continue
        documents.append(
            FilingDocument(
                file=file,
                type=cells[3] or "",
                description=cells[1] or None,
                size_bytes=int(cells[4]) if cells[4].isdigit() else None,
            )
        )
    return documents


def _text(fragment: str) -> str:
    return LexborHTMLParser(fragment).text(strip=True)
