"""A filing document as lines of plain text: one per paragraph, heading or table row."""

from collections.abc import Iterator
import re

from selectolax.lexbor import LexborHTMLParser
from selectolax.lexbor import LexborNode

_BLOCKS = frozenset(
    {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}
)
_CELLS = frozenset({"td", "th"})
_SPACE = re.compile(r"\s+")
# Inline XBRL keeps its machine-readable header in a hidden block.
_HIDDEN = '[style*="display:none"], [style*="display: none"], script, style, head'


def html_lines(raw: bytes) -> list[str]:
    text = raw.decode("utf-8", errors="replace")
    html_start = text.lower().find("<html")
    tree = LexborHTMLParser(text[html_start:] if html_start > 0 else text)
    for hidden in tree.css(_HIDDEN):
        hidden.decompose()
    root = tree.body or tree.root
    if root is None:
        return []
    lines: list[str] = []
    pending: list[str] = []
    for token in _tokens(root):
        if token is not None:
            pending.append(token)
            continue
        line = _SPACE.sub(" ", "".join(pending)).strip()
        if line:
            lines.append(line)
        pending = []
    line = _SPACE.sub(" ", "".join(pending)).strip()
    return [*lines, line] if line else lines


def text_lines(raw: bytes) -> list[str]:
    """A plain-text or XML document, one line per line that holds text."""
    text = raw.decode("utf-8", errors="replace")
    return [line for line in (_SPACE.sub(" ", line).strip() for line in text.splitlines()) if line]


def _tokens(node: LexborNode) -> Iterator[str | None]:
    """The text under `node` in document order, with None where a block ends a line."""
    for child in node.iter(include_text=True):
        tag = child.tag or ""
        if tag == "-text":
            yield child.text(deep=False) or ""
            continue
        if tag in _CELLS:
            yield " "
        yield from _tokens(child)
        if tag in _BLOCKS:
            yield None
