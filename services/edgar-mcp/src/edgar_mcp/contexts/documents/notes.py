"""The notes to a filing's financial statements: the SEC's page of each, `R{n}.htm`."""

import asyncio
from datetime import datetime
from datetime import UTC
import re

from pydantic import BaseModel
from pydantic import TypeAdapter
from selectolax.lexbor import LexborHTMLParser

from edgar_mcp.contexts.documents.sections import ParsedDocument
from edgar_mcp.contexts.documents.sections import Section
from edgar_mcp.contexts.documents.text import html_lines
from edgar_mcp.persistence import Persistence
from edgar_mcp.shared import CachedResponse
from edgar_mcp.upstream import FilingReport
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

_PREFIX = "note:"
# Forms whose filings carry XBRL financial statements, amendments included.
_WITH_STATEMENTS = ("10-K", "10-Q", "20-F", "40-F")
_YEAR = 365 * 24 * 60 * 60
# The SEC files its own disclosures, such as insider trading or cybersecurity, under "Notes":
# under its roles, or under the filer's own role with the SEC's title.
_SEC_ROLES = "http://xbrl.sec.gov/"
_SEC_DISCLOSURE = re.compile(
    r"pay\s+(?:vs\.?|versus)\s+performance|insider\s+trading\s+(?:arrangements|policies)"
    r"|cybersecurity|erroneously\s+awarded\s+compensation",
    re.IGNORECASE,
)
# Before about 2016 a report has no category, only its kind in its long name.
_DISCLOSURE = re.compile(r"\s-\s*Disclosure\s*-\s")
_NOT_A_NOTE = re.compile(
    r"\((?:Polic(?:y|ies)|Tables?|Details?(?:\s+Narrative)?|Narrative)\)\s*$", re.IGNORECASE
)


class Note(BaseModel):
    section: str
    title: str
    file: str


_NOTES = TypeAdapter(list[Note])


def lists_notes(form: str) -> bool:
    return form.startswith(_WITH_STATEMENTS)


def is_note(section: str | None) -> bool:
    return section is not None and section.strip().lower().startswith(_PREFIX)


def note_number(section: str) -> str:
    return section.strip().lower().removeprefix(_PREFIX).strip()


async def filing_notes(
    *, upstream: Upstream, persistence: Persistence, cik: int, accession: str, form: str
) -> list[Note]:
    """The filing's notes in the SEC's order; none for a form without XBRL statements."""
    if not lists_notes(form):
        return []
    key = f"notes:{accession}:v2"
    if (cached := await persistence.response_cache.get(key)) is not None:
        return _NOTES.validate_json(cached.body)
    try:
        reports = await upstream.filing_summary(cik, accession)
    except UpstreamError as error:
        if error.status != 404:
            raise
        reports = []
    notes = [
        Note(section=f"{_PREFIX}{number}", title=report.title, file=report.file)
        for number, report in enumerate(filter(_is_statement_note, reports), start=1)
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
    wanted = note_number(requested)
    return next((note for note in notes if note_number(note.section) == wanted), None)


async def read_note(*, upstream: Upstream, cik: int, accession: str, note: Note) -> ParsedDocument:
    raw = await upstream.document(cik, accession, note.file)
    lines = await asyncio.to_thread(_note_lines, raw.body)
    return ParsedDocument(
        lines=lines,
        sections=[Section(section=note.section, title=note.title, spans=[(0, len(lines))])],
        anchors=[],
    )


def _is_statement_note(report: FilingReport) -> bool:
    """A note to the financial statements, not a part of one nor one of the SEC's disclosures."""
    if report.category:
        listed_as_note = report.category == "Notes"
    else:
        listed_as_note = bool(_DISCLOSURE.search(report.long_name)) and not _NOT_A_NOTE.search(
            report.long_name
        )
    return (
        listed_as_note
        and report.parent_role is None
        and not report.role.startswith(_SEC_ROLES)
        and not _SEC_DISCLOSURE.match(report.title)
    )


def _note_lines(raw: bytes) -> list[str]:
    """The note's table, without the SEC's wrapper around the page."""
    report = LexborHTMLParser(raw).css_first("table.report")
    return html_lines(report.html.encode() if report and report.html else raw).lines
