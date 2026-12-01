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
_HIDDEN = "script, style, head"
# Inline XBRL keeps its machine-readable header in a hidden block, styled in any case and spacing.
_STYLED_DISPLAY = '[style*="display" i]'
_DISPLAY = re.compile(r"(?<![\w-])display\s*:\s*([^;]*)", re.IGNORECASE)
_IMPORTANT = re.compile(r"!\s*important\s*$", re.IGNORECASE)
_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
# The keywords a `display` value is made of; a declaration with any other word is invalid, and
# CSS ignores it.
_DISPLAY_KEYWORDS = frozenset(
    {
        "none",
        "contents",
        "block",
        "inline",
        "run-in",
        "flow",
        "flow-root",
        "table",
        "flex",
        "grid",
        "ruby",
        "list-item",
        "inline-block",
        "inline-table",
        "inline-flex",
        "inline-grid",
        "table-row-group",
        "table-header-group",
        "table-footer-group",
        "table-row",
        "table-cell",
        "table-column-group",
        "table-column",
        "table-caption",
        "ruby-base",
        "ruby-text",
        "ruby-base-container",
        "ruby-text-container",
        "inherit",
        "initial",
        "unset",
        "revert",
        "revert-layer",
    }
)
_PAGE_BREAK = '[style*="break-after" i], [style*="break-before" i]'
_BREAK_STYLE = re.compile(r"(?:page-)?break-(after|before)\s*:\s*(?:always|page)", re.IGNORECASE)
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
    page_break_before: bool = False


_NO_MARK = _Mark()


def html_lines(raw: bytes) -> DocumentText:
    text = _decode(raw)
    html_start = text.lower().find("<html")
    tree = LexborHTMLParser(text[html_start:] if html_start > 0 else text)
    for hidden in tree.css(_HIDDEN):
        hidden.decompose()
    for styled in tree.css(_STYLED_DISPLAY):
        if _hidden(styled.attributes.get("style") or ""):
            styled.decompose()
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
        style = node.attributes.get("style") or ""
        sides = {found.group(1).lower() for found in _BREAK_STYLE.finditer(style)}
        if sides:
            marks[node.mem_id] = marks.get(node.mem_id, _Mark()).model_copy(
                update={"page_break": "after" in sides, "page_break_before": "before" in sides}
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
    text = _decode(raw)
    lines = [line for line in (_SPACE.sub(" ", line).strip() for line in text.splitlines()) if line]
    return DocumentText(lines=lines, page_starts=[], anchors=[])


def _hidden(style: str) -> bool:
    """Whether the `display` that wins in `style` is `none`: the last one, or the last
    `!important` one when any is.
    """
    # A comment separates the words around it, as a space does.
    declared = [found.group(1) for found in _DISPLAY.finditer(_CSS_COMMENT.sub(" ", style))]
    values = [
        (_IMPORTANT.sub("", value).strip().lower(), bool(_IMPORTANT.search(value)))
        for value in declared
    ]
    valid = [
        (value, important)
        for value, important in values
        if value and set(value.split()) <= _DISPLAY_KEYWORDS
    ]
    winners = [value for value, important in valid if important] or [value for value, _ in valid]
    return bool(winners) and winners[-1] == "none"


def _decode(raw: bytes) -> str:
    """UTF-8, else Windows-1252, the encoding of older filings."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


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


def _tokens(root: LexborNode, marks: dict[int, _Mark]) -> Iterator[str | _Mark | None]:
    """`root`'s text in order: None ends a line, a mark starts an anchor or ends a page."""
    # A stack, not recursion: unclosed tags can nest deeper than Python's recursion limit.
    stack: list[tuple[Iterator[LexborNode], list[_Mark | None]]] = [
        (root.iter(include_text=True), [])
    ]
    while stack:
        children, closing = stack[-1]
        child = next(children, None)
        if child is None:
            stack.pop()
            yield from closing
            continue
        tag = child.tag or ""
        if tag == "-text":
            yield child.text(deep=False) or ""
            continue
        mark = marks.get(child.mem_id, _NO_MARK)
        if tag in _BLOCKS:
            # Text before a nested block, as in `<div>Overview<p>Revenue…`, is a line of its own.
            yield None
        if mark.page_break_before:
            yield _Mark(page_break=True)
        if mark.anchor is not None:
            yield _Mark(anchor=mark.anchor)
        if tag in _CELLS:
            yield " "
        after: list[_Mark | None] = [None] if tag in _BLOCKS else []
        if mark.page_break:
            after.append(_Mark(page_break=True))
        stack.append((child.iter(include_text=True), after))
