"""Reading the SEC's XML documents. Tags are matched by local name, since filers write the same
schema with and without namespace prefixes.
"""

from xml.etree.ElementTree import Element
from xml.etree.ElementTree import fromstring
from xml.etree.ElementTree import ParseError


def xml_root(raw: bytes) -> Element:
    # The standard parser fetches no external entity, and expat 2.4+ refuses entity bombs.
    try:
        return fromstring(raw)
    except ParseError as error:
        raise ValueError("not XML") from error


def local_name(tag: str) -> str:
    """`informationTable` for `{http://…}informationTable` or `ns1:informationTable`."""
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def child(parent: Element | None, name: str, via: str | None = None) -> Element | None:
    """`parent`'s child `name`, or its grandchild through `via` when there is one."""
    if parent is None:
        return None
    holder = child(parent, via) if via is not None else None
    elements = parent if holder is None else holder
    return next((element for element in elements if local_name(element.tag) == name), None)


def text_of(parent: Element | None, name: str) -> str | None:
    element = child(parent, name)
    text = (element.text or "").strip() if element is not None else ""
    return text or None
