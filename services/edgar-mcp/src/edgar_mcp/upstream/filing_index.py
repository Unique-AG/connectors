"""A filing index page on sec.gov: its form, dates, 8-K items and each document with its type."""

from datetime import date
import re

from pydantic import BaseModel
from selectolax.lexbor import LexborHTMLParser
from selectolax.lexbor import LexborNode

_FORM = re.compile(r"Form\s+(.+?)\s*(?:-\s|$)")
_ITEM = re.compile(r"Item\s+(\d+\.\d+)")
_FILER = re.compile(r"(?P<name>.*?)\s*\((?P<role>[^)]*)\)\s*CIK:\s*(?P<cik>\d{1,10})")


class FilingDocument(BaseModel):
    file: str
    type: str
    description: str | None
    size_bytes: int | None


class Filer(BaseModel):
    cik: int
    name: str
    # As the page names it: `Filer`, `Subject` for the company a Schedule 13D or 13G is about,
    # `Filed by` for its holder, `Issuer` and `Reporting` for an insider's form.
    role: str


class FilingIndex(BaseModel):
    # The company, and for some forms its insiders, a holder or a subject company.
    filers: list[Filer]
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
    return FilingIndex(
        filers=[
            Filer(cik=int(match["cik"]), name=match["name"], role=match["role"])
            for name in tree.css(".companyName")
            if (match := _FILER.match(name.text(strip=True)))
        ],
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
