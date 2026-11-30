"""Where a 10-K's Items really are when they point elsewhere, adapted from edgartools' index."""

# Adapted from edgartools 6.5.0, `edgar/documents/cross_reference_index.py` (the cross-reference
# index table, its page ranges and the page-offset calibration from printed footers) and
# `edgar/documents/section_size_bands.py` (what reads as a pointer), under the MIT License:
#
# Copyright (c) 2022-present Dwight Gunning <dgunning@gmail.com>
#
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software
# and associated documentation files (the "Software"), to deal in the Software without
# restriction, including without limitation the rights to use, copy, modify, merge, publish,
# distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the
# Software is furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all copies or
# substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING
# BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
# NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
# DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
#
# edgartools reads the index from the HTML and slices HTML by page; here both work on the lines
# the splitter already has, with the page breaks `html_lines` records.

from bisect import bisect_right
from collections import Counter
import re

from pydantic import BaseModel

from edgar_mcp.contexts.documents.text import DocumentText

_INDEX_HEADING = re.compile(r"form\s+10-k\s+cross[- ]?reference\s+index", re.IGNORECASE)
_INDEX_PART = re.compile(r"part\s+(iv|i{1,3})\b", re.IGNORECASE)
_INDEX_ITEM = re.compile(r"(?:item\s+)?(\d{1,2}[a-c]?)\.?\s+(\S.*)", re.IGNORECASE)
_PAGE_TOKEN = re.compile(r"(?:\d{1,3}(?:-\d{1,3})?|\([a-z]\)|[*†‡§]+)[*†‡§]*,?", re.IGNORECASE)
_CONTINUATION = re.compile(r"[\d,\s*†‡§-]*\d[\d,\s*†‡§-]*")
_RANGE = re.compile(r"(\d{1,3})(?:-(\d{1,3}))?")
_DASH_BETWEEN_DIGITS = re.compile(r"(\d)\s*[-‐‑–—]\s*(\d)")
# A row that is neither an Item nor pages, such as `Page(s)`, before the index ends.
_INDEX_NOISE_CHARACTERS = 30
_INDEX_NOISE_LINES = 3
_INDEX_MAX_LINES = 120

_BARE_FOOTER = re.compile(r"(?:page\s+)?((?:[A-Z]{1,2}-)?\d{1,3})", re.IGNORECASE)
_WORDED_FOOTER = re.compile(r"(\d{1,3})\s+\S.*|.*\S\s(\d{1,3})")
_FOOTER_WORDS = re.compile(r"form\s+10-k|annual\s+report|\|", re.IGNORECASE)
_FOOTER_CHARACTERS = 80
_FOOTER_LINES = 3
# An offset counts only when this many footers agree on it, and they are this share of all read.
_MIN_OFFSET_SUPPORT = 10
_MIN_OFFSET_SHARE = 0.6

_POINTER = re.compile(
    r"incorporated\s+(?:herein\s+)?by\s+reference"
    r"|reference\s+is\s+made\s+to"
    r"|\brefer\s+to\b[^.;]{0,160}?\bpages?\s+(?:[A-Z]{1,2}-)?\d"
    r"|\b(?:set\s+forth|submitted|included|presented|listed|contained|appears?)\b"
    r"[^.;]{0,120}?"
    r"(?:\bItem\s*\d|\bPart\s+[IVXL]+\b|separate\s+section|Annual\s+Report"
    r"|Financial\s+Statements?\s+and\s+Notes"
    r"|financial\s+(?:table\s+of\s+contents|section)|pages?\s+(?:[A-Z]{1,2}-)?\d)",
    re.IGNORECASE,
)
_POINTER_CHARACTERS = 1_500
_POINTER_OFFSET = 400
_PAGE_SPAN = re.compile(
    r"\bpages?\s+((?:[A-Z]{1,2}-)?\d{1,3})\s*(?:[-‐‑–—]|through|to)\s*((?:[A-Z]{1,2}-)?\d{1,3})",
    re.IGNORECASE,
)
_ONE_PAGE = re.compile(r"\bpages?\s+((?:[A-Z]{1,2}-)?\d{1,3})\b", re.IGNORECASE)
_ANOTHER_DOCUMENT = re.compile(r"proxy\s+statement|exhibit\s+13", re.IGNORECASE)
# The heading a 10-K's referred part starts with, looked up in the filing's own contents.
REFERRED_HEADINGS = {
    "7": re.compile(r"management[’'`]?s\s+discussion\s+and\s+analysis", re.IGNORECASE),
    "8": re.compile(
        r"report\s+of\s+independent\s+registered\s+public\s+accounting\s+firm", re.IGNORECASE
    ),
}
_CONTENTS_LOOKAHEAD = 4
_HEADING_CHARACTERS = 200

type Span = tuple[int, int]


class IndexRow(BaseModel):
    item: str
    title: str
    spans: list[Span]


class PageMap:
    """The document's printed pages: the lines each holds and the number it prints."""

    def __init__(self, document: DocumentText) -> None:
        self._starts: list[int] = [0, *document.page_starts]
        self._line_count: int = len(document.lines)
        footers = [
            _footer(document.lines, start, end)
            for start, end in zip(self._starts, [*self._starts[1:], self._line_count], strict=True)
        ]
        labels = [footer[1] if footer else None for footer in footers]
        # The lines that hold a printed page number, which no table reads as its own.
        self.footer_lines: frozenset[int] = frozenset(footer[0] for footer in footers if footer)
        self._by_label: dict[str, int] = {}
        for page, label in enumerate(labels):
            if label is not None and not label.isdecimal():
                self._by_label.setdefault(label.upper(), page)
        self._offset: int | None = _page_offset(labels)

    def page_of(self, line: int) -> int:
        return bisect_right(self._starts, line) - 1

    def page_lines(self, page: int) -> Span:
        end = self._starts[page + 1] if page + 1 < len(self._starts) else self._line_count
        return self._starts[page], end

    def page_of_label(self, label: str) -> int | None:
        if not label.isdecimal():
            return self._by_label.get(label.upper())
        if self._offset is None:
            return None
        page = int(label) + self._offset
        return page if 0 <= page < len(self._starts) else None

    def span(self, first: str, last: str) -> Span | None:
        start, end = self.page_of_label(first), self.page_of_label(last)
        if start is None or end is None or end < start:
            return None
        return self.page_lines(start)[0], self.page_lines(end)[1]


def refers_elsewhere(text: str) -> bool:
    """Whether a short Item's text points to another part of the filing for its content."""
    if len(text) > _POINTER_CHARACTERS:
        return False
    match = _POINTER.search(text)
    return match is not None and match.start() <= _POINTER_OFFSET


def cross_reference_index(document: DocumentText, pages: PageMap) -> list[IndexRow]:
    """The Items of a `Form 10-K Cross-Reference Index` table and the lines its pages hold."""
    lines = document.lines
    heading = next(
        (
            number
            for number in range(len(lines) - 1, -1, -1)
            if len(lines[number]) <= _HEADING_CHARACTERS and _INDEX_HEADING.search(lines[number])
        ),
        None,
    )
    if heading is None:
        return []
    rows: list[tuple[str, str, list[str]]] = []
    noise = 0
    for number in range(heading + 1, min(len(lines), heading + 1 + _INDEX_MAX_LINES)):
        if number in pages.footer_lines:
            continue
        text = _DASH_BETWEEN_DIGITS.sub(r"\1-\2", lines[number])
        if _INDEX_PART.match(text):
            noise = 0
            continue
        if item := _INDEX_ITEM.fullmatch(text):
            title, ranges = _split_pages(item.group(2))
            rows.append((item.group(1).upper(), title, ranges))
            noise = 0
            continue
        if rows and _CONTINUATION.fullmatch(text):
            rows[-1][2].extend(_ranges(text))
            continue
        noise += 1
        if (rows and len(text) > _INDEX_NOISE_CHARACTERS) or noise > _INDEX_NOISE_LINES:
            break
    risk = next((row for row in rows if row[0] == "1A"), None)
    if risk is None or "risk factor" not in risk[1].lower() or not risk[2]:
        return []
    found: list[IndexRow] = []
    for item, title, ranges in rows:
        spans = [
            span
            for first, last in (_bounds(text) for text in ranges)
            if (span := pages.span(first, last))
        ]
        if spans and item not in {row.item for row in found}:
            found.append(IndexRow(item=item, title=title, spans=merge_spans(spans)))
    return found


def pointed_pages(text: str, pages: PageMap) -> tuple[Span | None, int | None]:
    """The pages a pointer names: a range's lines, or the first line of the one page it names."""
    if _ANOTHER_DOCUMENT.search(text):
        return None, None
    if span := _PAGE_SPAN.search(text):
        return pages.span(span.group(1), span.group(2)), None
    if page := _ONE_PAGE.search(text):
        number = pages.page_of_label(page.group(1))
        return None, pages.page_lines(number)[0] if number is not None else None
    return None, None


def contents_start(lines: list[str], pages: PageMap, *, item: str, avoid_page: int) -> int | None:
    """The first line of the page a contents listing gives for a referred part's heading."""
    heading = REFERRED_HEADINGS[item]
    for number, line in enumerate(lines):
        if len(line) > _HEADING_CHARACTERS or not heading.search(line):
            continue
        for later in lines[number : number + _CONTENTS_LOOKAHEAD + 1]:
            label = _contents_page(later)
            if label is None:
                continue
            page = pages.page_of_label(label)
            if page is None or abs(page - avoid_page) <= 1:
                break
            start, end = pages.page_lines(page)
            if any(heading.search(text) for text in lines[start:end]):
                return start
            break
    return None


def _footer(lines: list[str], start: int, end: int) -> tuple[int, str] | None:
    """The line among a page's last few that prints its number, and that number."""
    for number in range(end - 1, max(start, end - _FOOTER_LINES) - 1, -1):
        line = lines[number]
        if bare := _BARE_FOOTER.fullmatch(line):
            return number, bare.group(1)
        worded = _WORDED_FOOTER.fullmatch(line) if len(line) <= _FOOTER_CHARACTERS else None
        if worded and _FOOTER_WORDS.search(line):
            return number, worded.group(1) or worded.group(2)
    return None


def _page_offset(labels: list[str | None]) -> int | None:
    votes = Counter(
        page - int(label)
        for page, label in enumerate(labels)
        if label is not None and label.isdecimal()
    )
    if not votes:
        return None
    offset, support = votes.most_common(1)[0]
    if support >= _MIN_OFFSET_SUPPORT and support >= _MIN_OFFSET_SHARE * sum(votes.values()):
        return offset
    return None


def _split_pages(row: str) -> tuple[str, list[str]]:
    """An index row's title, and its page ranges such as `4-36` or `121`."""
    words = row.split()
    cut = len(words)
    while cut > 0 and _PAGE_TOKEN.fullmatch(words[cut - 1]):
        cut -= 1
    title = " ".join(words[:cut]).removesuffix("Not Applicable").removesuffix("Not applicable")
    return title.strip(), _ranges(" ".join(words[cut:]))


def _ranges(text: str) -> list[str]:
    return [match.group(0) for match in _RANGE.finditer(re.sub(r"\([a-z]\)", "", text))]


def _bounds(text: str) -> tuple[str, str]:
    first, _, last = text.partition("-")
    return first, last or first


def _contents_page(line: str) -> str | None:
    if bare := _BARE_FOOTER.fullmatch(line):
        return bare.group(1)
    trailing = re.search(r"\s((?:[A-Z]{1,2}-)?\d{1,3})$", line)
    return trailing.group(1) if trailing else None


def merge_spans(spans: list[Span]) -> list[Span]:
    """`spans` in order, those that overlap or touch joined into one."""
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged
