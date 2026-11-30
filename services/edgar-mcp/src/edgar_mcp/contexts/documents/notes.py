"""The notes to a filing's financial statements, as the SEC renders them from its XBRL: one
page, `R{n}.htm`, per note, listed in `FilingSummary.xml`. `note:3` is the third.
"""

import asyncio
from datetime import datetime
from datetime import UTC

from pydantic import BaseModel
from pydantic import TypeAdapter
from selectolax.lexbor import LexborHTMLParser

from edgar_mcp.contexts.documents.sections import ParsedDocument
from edgar_mcp.contexts.documents.sections import Section
from edgar_mcp.contexts.documents.text import html_lines
from edgar_mcp.persistence import Persistence
from edgar_mcp.shared import CachedResponse
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

NOTE_PREFIX = "note:"
# Forms whose filings carry XBRL financial statements, amendments included.
_WITH_STATEMENTS = ("10-K", "10-Q", "20-F", "40-F")
_YEAR = 365 * 24 * 60 * 60


class Note(BaseModel):
    section: str
    title: str
    file: str


_NOTES = TypeAdapter(list[Note])


def is_note(section: str | None) -> bool:
    return section is not None and section.strip().lower().startswith(NOTE_PREFIX)


async def filing_notes(
    *, upstream: Upstream, persistence: Persistence, cik: int, accession: str, form: str
) -> list[Note]:
    """The filing's notes in order; none for a form without financial statements, or a filing
    without XBRL. Kept beside the filing's other pages, so a filing without them is asked once.
    """
    if not form.startswith(_WITH_STATEMENTS):
        return []
    key = f"notes:{accession}:v1"
    if (cached := await persistence.response_cache.get(key)) is not None:
        return _NOTES.validate_json(cached.body)
    try:
        reports = (await upstream.filing_summary(cik, accession)).value
    except UpstreamError as error:
        if error.status != 404:
            raise
        reports = []
    notes = [
        Note(section=f"{NOTE_PREFIX}{number}", title=report.title, file=report.file)
        for number, report in enumerate(
            (report for report in reports if report.category == "Notes"), start=1
        )
    ]
    await persistence.response_cache.put(
        key,
        CachedResponse(
            body=_NOTES.dump_json(notes),
            content_type="application/json",
            fetched_at=datetime.now(UTC),
        ),
        kind="filing_notes",
        ttl_seconds=_YEAR,
    )
    return notes


def find_note(notes: list[Note], requested: str) -> Note | None:
    wanted = requested.strip().lower().replace(" ", "")
    return next((note for note in notes if note.section == wanted), None)


async def read_note(*, upstream: Upstream, cik: int, accession: str, note: Note) -> ParsedDocument:
    raw = await upstream.document(cik, accession, note.file)
    lines = await asyncio.to_thread(_note_lines, raw.body)
    return ParsedDocument(
        lines=lines,
        sections=[Section(section=note.section, title=note.title, spans=[(0, len(lines))])],
        anchors=[],
    )


def _note_lines(raw: bytes) -> list[str]:
    """The note's table, without the SEC's wrapper around the page."""
    report = LexborHTMLParser(raw).css_first("table.report")
    return html_lines(report.html.encode() if report and report.html else raw).lines
