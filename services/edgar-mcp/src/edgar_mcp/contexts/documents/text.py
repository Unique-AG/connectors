"""A filing document as lines of plain text: one per paragraph, heading or table row."""

from collections.abc import Iterator
import re

from pydantic import BaseModel
from selectolax.lexbor import LexborHTMLParser
from selectolax.lexbor import LexborNode

_BLOCKS = frozenset(
    {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}
)
_CELLS = frozenset({"td", "th"})
_SPACE = re.compile(r"\s+")
# Inline XBRL keeps its machine-readable header in a hidden block.
_HIDDEN = '[style*="display:none"], [style*="display: none"], script, style, head'
_PAGE_BREAK = '[style*="page-break-after"], [style*="break-after"]'
_BREAK_STYLE = re.compile(r"(?:page-)?break-after\s*:\s*(?:always|page)", re.IGNORECASE)
_CONTENTS_ITEM = re.compile(r"(?:item\s+)?(\d{1,2}[a-c]?)\.?", re.IGNORECASE)
_PAGE_NUMBER = re.compile(r"(?:[A-Z]{1,2}-)?\d{1,3}")


class Anchor(BaseModel):
    line: int
    id: str


class ContentsEntry(BaseModel):
    item: str
    anchor: str


class DocumentText(BaseModel):
    lines: list[str]
    # The first line of each printed page after the first, from the filing's page breaks.
    page_starts: list[int]
    # Every place the document links to from inside itself, such as a table of contents entry.
    anchors: list[Anchor]
    # Table of contents rows that give an Item and link to where it starts.
    contents: list[ContentsEntry] = []


class _Mark(BaseModel):
    anchor: str | None = None
    page_break: bool = False


def html_lines(raw: bytes) -> DocumentText:
    text = raw.decode("utf-8", errors="replace")
    html_start = text.lower().find("<html")
    tree = LexborHTMLParser(text[html_start:] if html_start > 0 else text)
    for hidden in tree.css(_HIDDEN):
        hidden.decompose()
    root = tree.body or tree.root
    if root is None:
        return DocumentText(lines=[], page_starts=[], anchors=[])
    linked = {
        target[1:] for link in tree.css('a[href^="#"]') if (target := link.attributes.get("href"))
    }
    marks: dict[int, _Mark] = {}
    for node in tree.css("[id], a[name]"):
        name = node.attributes.get("id") or node.attributes.get("name")
        if name in linked:
            marks[node.mem_id] = _Mark(anchor=name)
    for node in tree.css(_PAGE_BREAK):
        if _BREAK_STYLE.search(node.attributes.get("style") or ""):
            marks[node.mem_id] = marks.get(node.mem_id, _Mark()).model_copy(
                update={"page_break": True}
            )
    lines: list[str] = []
    page_starts: list[int] = []
    anchors: list[Anchor] = []
    pending: list[str] = []
    for token in _tokens(root, marks):
        if isinstance(token, str):
            pending.append(token)
            continue
        if token is None or token.page_break:
            line = _SPACE.sub(" ", "".join(pending)).strip()
            if line:
                lines.append(line)
            pending = []
        if token is None:
            continue
        if token.anchor is not None:
            anchors.append(Anchor(line=len(lines), id=token.anchor))
        if token.page_break and lines and (not page_starts or page_starts[-1] < len(lines)):
            page_starts.append(len(lines))
    line = _SPACE.sub(" ", "".join(pending)).strip()
    if line:
        lines.append(line)
    return DocumentText(
        lines=lines, page_starts=page_starts, anchors=anchors, contents=_contents(tree)
    )


def text_lines(raw: bytes) -> DocumentText:
    """A plain-text or XML document, one line per line that holds text."""
    text = raw.decode("utf-8", errors="replace")
    lines = [line for line in (_SPACE.sub(" ", line).strip() for line in text.splitlines()) if line]
    return DocumentText(lines=lines, page_starts=[], anchors=[])


def _contents(tree: LexborHTMLParser) -> list[ContentsEntry]:
    """Rows such as `Business | I | 1 | 5`: a link, then an Item, then a page number."""
    entries: list[ContentsEntry] = []
    for link in tree.css('a[href^="#"]'):
        row = link.parent
        while row is not None and row.tag != "tr":
            row = row.parent
        href = link.attributes.get("href") or ""
        if row is None or len(href) < 2:
            continue
        cells = [_SPACE.sub(" ", cell.text()).strip() for cell in row.css("td, th")]
        codes = [
            (number, found.group(1).upper())
            for number, cell in enumerate(cells)
            if (found := _CONTENTS_ITEM.fullmatch(cell))
        ]
        if codes and any(_PAGE_NUMBER.fullmatch(cell) for cell in cells[codes[0][0] + 1 :]):
            entries.append(ContentsEntry(item=codes[0][1], anchor=href[1:]))
    return entries


def _tokens(node: LexborNode, marks: dict[int, _Mark]) -> Iterator[str | _Mark | None]:
    """`node`'s text in order: None ends a line, a mark starts an anchor or ends a page."""
    for child in node.iter(include_text=True):
        tag = child.tag or ""
        if tag == "-text":
            yield child.text(deep=False) or ""
            continue
        mark = marks.get(child.mem_id)
        if mark is not None and mark.anchor is not None:
            yield _Mark(anchor=mark.anchor)
        if tag in _CELLS:
            yield " "
        yield from _tokens(child, marks)
        if tag in _BLOCKS:
            yield None
        if mark is not None and mark.page_break:
            yield _Mark(page_break=True)
