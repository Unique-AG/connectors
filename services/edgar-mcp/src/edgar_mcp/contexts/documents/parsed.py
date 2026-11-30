"""A document split into sections, cached in Postgres beside the raw document, so a 10-K is
parsed once rather than once per page. A new parser version gets new keys.
"""

import asyncio
from datetime import datetime
from datetime import UTC

from pydantic import TypeAdapter

from edgar_mcp.contexts.documents.sections import Section
from edgar_mcp.contexts.documents.sections import split_sections
from edgar_mcp.contexts.documents.sections import WHOLE_DOCUMENT
from edgar_mcp.contexts.documents.text import html_lines
from edgar_mcp.contexts.documents.text import text_lines
from edgar_mcp.persistence import Persistence
from edgar_mcp.shared import CachedResponse
from edgar_mcp.upstream import FilingDocument
from edgar_mcp.upstream import Upstream

PARSER_VERSION = 1
_SECTIONS = TypeAdapter(list[Section])
_YEAR = 365 * 24 * 60 * 60
_HTML = (".htm", ".html")
_TEXT = (".txt", ".xml")


class NotReadableError(Exception):
    def __init__(self, file: str) -> None:
        super().__init__(
            f"{file} is not a text document, such as an image or a data file; read an .htm, "
            ".txt or .xml file of the filing."
        )


async def parsed_sections(
    *,
    upstream: Upstream,
    persistence: Persistence,
    cik: int,
    accession: str,
    document: FilingDocument,
    form: str | None,
) -> list[Section]:
    """The document's sections: its Items when `form` is given and it has them, else the whole
    document as one section.
    """
    file = document.file
    if not file.lower().endswith(_HTML + _TEXT):
        raise NotReadableError(file)
    key = f"parsed:{accession}:{file}:{form or WHOLE_DOCUMENT}:v{PARSER_VERSION}"
    cached = await persistence.response_cache.get(key)
    if cached is not None:
        return _SECTIONS.validate_json(cached.body)
    raw = await upstream.document(cik, accession, file)
    sections = await asyncio.to_thread(_parse, raw.body, file=file, form=form)
    await persistence.response_cache.put(
        key,
        CachedResponse(
            body=_SECTIONS.dump_json(sections),
            content_type="application/json",
            fetched_at=datetime.now(UTC),
        ),
        kind="parsed_filing",
        ttl_seconds=_YEAR,
    )
    return sections


def _parse(raw: bytes, *, file: str, form: str | None) -> list[Section]:
    lines = html_lines(raw) if file.lower().endswith(_HTML) else text_lines(raw)
    if form is None:
        return [Section(section=WHOLE_DOCUMENT, title="Whole document", text="\n".join(lines))]
    return split_sections(lines, form=form)
