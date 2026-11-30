"""Splits a filing's main document into its Items, such as `1A` in a 10-K or `2.02` in an 8-K."""

from itertools import accumulate
import re
from typing import Literal

from pydantic import BaseModel

from edgar_mcp.contexts.documents.cross_reference import contents_start
from edgar_mcp.contexts.documents.cross_reference import cross_reference_index
from edgar_mcp.contexts.documents.cross_reference import merge_spans
from edgar_mcp.contexts.documents.cross_reference import PageMap
from edgar_mcp.contexts.documents.cross_reference import pointed_pages
from edgar_mcp.contexts.documents.cross_reference import REFERRED_HEADINGS
from edgar_mcp.contexts.documents.cross_reference import refers_elsewhere
from edgar_mcp.contexts.documents.cross_reference import Span
from edgar_mcp.contexts.documents.text import Anchor
from edgar_mcp.contexts.documents.text import DocumentText
from edgar_mcp.contexts.filings import EIGHT_K_ITEM_TITLES

_CODE = r"\d{1,2}[a-c]?(?:\.\d{2})?"
# `Item 1A. Risk Factors`, and a heading for several Items such as `Items 1 and 2. Business`.
_ITEM = re.compile(
    rf"items?\s+({_CODE})((?:\s*(?:,|and|&)\s*(?:items?\s+)?{_CODE})*)\s*[.:\-–—]?\s*(.{{0,150}})",
    re.IGNORECASE,
)
_PART = re.compile(r"part\s+(iv|iii|ii|i)\b", re.IGNORECASE)
_MAX_HEADING_CHARS = 200
WHOLE_DOCUMENT = "document"

TEN_K_ITEMS = {
    "1": "Business",
    "1A": "Risk Factors",
    "1B": "Unresolved Staff Comments",
    "1C": "Cybersecurity",
    "2": "Properties",
    "3": "Legal Proceedings",
    "4": "Mine Safety Disclosures",
    "5": "Market for Registrant's Common Equity, Related Stockholder Matters and Issuer "
    "Purchases of Equity Securities",
    "6": "[Reserved]",
    "7": "Management's Discussion and Analysis of Financial Condition and Results of Operations",
    "7A": "Quantitative and Qualitative Disclosures About Market Risk",
    "8": "Financial Statements and Supplementary Data",
    "9": "Changes in and Disagreements with Accountants on Accounting and Financial Disclosure",
    "9A": "Controls and Procedures",
    "9B": "Other Information",
    "9C": "Disclosure Regarding Foreign Jurisdictions that Prevent Inspections",
    "10": "Directors, Executive Officers and Corporate Governance",
    "11": "Executive Compensation",
    "12": "Security Ownership of Certain Beneficial Owners and Management and Related "
    "Stockholder Matters",
    "13": "Certain Relationships and Related Transactions, and Director Independence",
    "14": "Principal Accountant Fees and Services",
    "15": "Exhibits and Financial Statement Schedules",
    "16": "Form 10-K Summary",
}
TEN_Q_ITEMS = {
    "1": "Financial Statements",
    "2": "Management's Discussion and Analysis of Financial Condition and Results of Operations",
    "3": "Quantitative and Qualitative Disclosures About Market Risk",
    "4": "Controls and Procedures",
    "II-1": "Legal Proceedings",
    "II-1A": "Risk Factors",
    "II-2": "Unregistered Sales of Equity Securities and Use of Proceeds",
    "II-3": "Defaults Upon Senior Securities",
    "II-4": "Mine Safety Disclosures",
    "II-5": "Other Information",
    "II-6": "Exhibits",
}


class Section(BaseModel):
    section: str
    title: str
    # The document's lines it holds, as [start, end) ranges in reading order.
    spans: list[Span]
    # Other Items its heading also names, such as `2` in `Items 1 and 2`.
    also: list[str] = []
    # `reference`: its own short text, then the part of the filing it points to. `index`: the
    # pages the filing's cross-reference index gives for it.
    source: Literal["heading", "reference", "index"] = "heading"


class ParsedDocument(BaseModel):
    lines: list[str]
    # Its Items in order; empty when it has none.
    sections: list[Section]
    anchors: list[Anchor]

    def whole(self) -> Section:
        return Section(section=WHOLE_DOCUMENT, title="Whole document", spans=[(0, len(self.lines))])

    def listed(self) -> list[Section]:
        return self.sections or [self.whole()]

    def text(self, section: Section) -> str:
        return "\n".join(line for start, end in section.spans for line in self.lines[start:end])

    def offset_of(self, section: Section, line: int) -> int | None:
        """Where `line` starts in `section`'s text, or None when the section does not hold it."""
        before = 0
        for start, end in section.spans:
            if start <= line < end:
                return before + sum(len(text) + 1 for text in self.lines[start:line])
            before += sum(len(text) + 1 for text in self.lines[start:end])
        return None


def split_document(document: DocumentText, *, form: str) -> ParsedDocument:
    """The document's Items in order, each where its text really is."""
    lines = document.lines
    annual = form.removesuffix("/A") == "10-K"
    headings = _longest_runs(_headings(lines, form=form), lines=lines)
    if not headings and annual:
        headings = _contents_headings(document)
    # A page header such as `Item 2, 3, 4` names Items that have their own headings.
    own = {heading.key for heading in headings}
    headings = [
        heading.model_copy(update={"also": [code for code in heading.also if code not in own]})
        for heading in headings
    ]
    sections = [
        Section(
            section=heading.key,
            title=_title(heading, form=form),
            spans=[
                (
                    heading.line,
                    headings[index + 1].line if index + 1 < len(headings) else len(lines),
                )
            ],
            also=heading.also,
        )
        for index, heading in enumerate(headings)
    ]
    if annual:
        sections = _where_items_point(sections, document)
    return ParsedDocument(lines=lines, sections=sections, anchors=document.anchors)


def find_section(document: ParsedDocument, requested: str) -> Section | None:
    """The section named `requested`, any case; in a 10-Q, `1A` also finds `II-1A`."""
    wanted = requested.strip().upper().removeprefix("ITEM").strip().rstrip(".")
    if wanted == WHOLE_DOCUMENT.upper():
        return document.whole()
    for section in document.sections:
        if wanted in (section.section.upper(), *section.also):
            return section
    matches = [part for part in document.sections if part.section.upper() == f"II-{wanted}"]
    return matches[0] if len(matches) == 1 else None


class _Heading(BaseModel):
    line: int
    key: str
    also: list[str]
    words: str


def _headings(lines: list[str], *, form: str) -> list[_Heading]:
    quarterly = form.removesuffix("/A") == "10-Q"
    part = ""
    headings: list[_Heading] = []
    for number, line in enumerate(lines):
        if len(line) > _MAX_HEADING_CHARS:
            continue
        if part_match := _PART.match(line):
            part = part_match.group(1).upper()
        if item := _ITEM.fullmatch(line):
            prefix = "II-" if quarterly and part == "II" else ""
            others: list[str] = re.findall(_CODE, item.group(2), re.IGNORECASE)
            headings.append(
                _Heading(
                    line=number,
                    key=f"{prefix}{item.group(1).upper()}",
                    also=[f"{prefix}{code.upper()}" for code in others],
                    words=item.group(3).strip(),
                )
            )
    return headings


def _contents_headings(document: DocumentText) -> list[_Heading]:
    """Where the table of contents links each Item, for a filing whose body never says `Item`."""
    lines_by_anchor = {anchor.id: anchor.line for anchor in document.anchors}
    starts: dict[str, int] = {}
    for entry in document.contents:
        line = lines_by_anchor.get(entry.anchor)
        if line is not None and entry.item in TEN_K_ITEMS and line not in starts.values():
            starts.setdefault(entry.item, line)
    return sorted(
        (_Heading(line=line, key=item, also=[], words="") for item, line in starts.items()),
        key=lambda heading: heading.line,
    )


def _longest_runs(headings: list[_Heading], *, lines: list[str]) -> list[_Heading]:
    """Per Item, the first heading of its longest run, ignoring everything before the body."""
    characters_before = list(accumulate((len(line) for line in lines), initial=0))
    runs: list[tuple[_Heading, int]] = []
    for index, heading in enumerate(headings):
        if runs and runs[-1][0].key == heading.key:
            continue
        following = next(
            (later.line for later in headings[index:] if later.key != heading.key), len(lines)
        )
        runs.append((heading, characters_before[following] - characters_before[heading.line]))
    first_key = runs[0][0].key if runs else ""
    body_start = max(
        ((heading.line, length) for heading, length in runs if heading.key == first_key),
        key=lambda run: run[1],
        default=(0, 0),
    )[0]
    best: dict[str, tuple[_Heading, int]] = {}
    for heading, length in runs:
        if heading.line < body_start:
            continue
        if heading.key not in best or length > best[heading.key][1]:
            best[heading.key] = (heading, length)
    return sorted((heading for heading, _ in best.values()), key=lambda heading: heading.line)


def _where_items_point(sections: list[Section], document: DocumentText) -> list[Section]:
    """A 10-K's Items with the parts of the filing they point to, rather than only the pointer."""
    pages = PageMap(document)
    if index := cross_reference_index(document, pages):
        return [
            Section(
                section=row.item,
                title=TEN_K_ITEMS.get(row.item) or row.title,
                spans=row.spans,
                source="index",
            )
            for row in index
        ]
    lines = document.lines
    pointed: dict[str, Span] = {}
    for section in sections:
        [(own_start, own_end)] = section.spans
        text = "\n".join(lines[own_start:own_end])
        if not refers_elsewhere(text):
            continue
        span, start = pointed_pages(text, pages)
        if span is None and start is None and section.section in REFERRED_HEADINGS:
            start = contents_start(
                lines, pages, item=section.section, avoid_page=pages.page_of(own_start)
            )
        if span is None and start is not None:
            span = (start, _end_of_part_holding(sections, start))
        if span is not None and span[0] < span[1] and (span[1] <= own_start or span[0] >= own_end):
            pointed[section.section] = span
    # Item 7's part runs on to the end of the financial section unless Item 8 starts inside it.
    mdna, statements = pointed.get("7"), pointed.get("8")
    if mdna and statements and mdna[0] < statements[0] < mdna[1]:
        pointed["7"] = (mdna[0], statements[0])
    taken = merge_spans(list(pointed.values()))
    resolved: list[Section] = []
    for section in sections:
        if span := pointed.get(section.section):
            resolved.append(
                section.model_copy(update={"spans": [*section.spans, span], "source": "reference"})
            )
        elif spans := _without(section.spans, taken):
            resolved.append(section.model_copy(update={"spans": spans}))
    return resolved


def _end_of_part_holding(sections: list[Section], line: int) -> int:
    return next(
        (end for section in sections for start, end in section.spans if start <= line < end),
        line,
    )


def _without(spans: list[Span], taken: list[Span]) -> list[Span]:
    """`spans` less every line in `taken`."""
    left: list[Span] = []
    for start, end in spans:
        cursor = start
        for taken_start, taken_end in taken:
            if taken_end <= cursor or taken_start >= end:
                continue
            if taken_start > cursor:
                left.append((cursor, taken_start))
            cursor = max(cursor, taken_end)
        if cursor < end:
            left.append((cursor, end))
    return left


def _title(heading: _Heading, *, form: str) -> str:
    base = form.removesuffix("/A")
    table = {"10-K": TEN_K_ITEMS, "10-Q": TEN_Q_ITEMS, "8-K": EIGHT_K_ITEM_TITLES}.get(base, {})
    words = heading.words.rstrip(".").strip()
    if heading.also:
        named = [table.get(code) for code in (heading.key, *heading.also)]
        return words or " and ".join(title for title in named if title) or f"Item {heading.key}"
    return table.get(heading.key) or words or f"Item {heading.key}"
