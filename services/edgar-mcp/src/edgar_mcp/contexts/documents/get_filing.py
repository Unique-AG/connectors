from bisect import bisect_right
from itertools import accumulate
from itertools import islice
import logging
import re

from pydantic import BaseModel

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import main_tickers
from edgar_mcp.contexts.companies import resolve_cik
from edgar_mcp.contexts.documents.cross_reference import refers_elsewhere
from edgar_mcp.contexts.documents.cursor import decode_cursor
from edgar_mcp.contexts.documents.cursor import encode_cursor
from edgar_mcp.contexts.documents.cursor import Position
from edgar_mcp.contexts.documents.models import DocumentRef
from edgar_mcp.contexts.documents.models import GetFilingResult
from edgar_mcp.contexts.documents.models import Match
from edgar_mcp.contexts.documents.models import SectionRef
from edgar_mcp.contexts.documents.models import SectionText
from edgar_mcp.contexts.documents.notes import filing_notes
from edgar_mcp.contexts.documents.notes import find_note
from edgar_mcp.contexts.documents.notes import is_note
from edgar_mcp.contexts.documents.notes import lists_notes
from edgar_mcp.contexts.documents.notes import Note
from edgar_mcp.contexts.documents.notes import read_note
from edgar_mcp.contexts.documents.parsed import is_readable_file
from edgar_mcp.contexts.documents.parsed import parsed_document
from edgar_mcp.contexts.documents.sections import find_section
from edgar_mcp.contexts.documents.sections import ParsedDocument
from edgar_mcp.contexts.documents.sections import Section
from edgar_mcp.contexts.documents.sections import WHOLE_DOCUMENT
from edgar_mcp.contexts.filings import EIGHT_K_ITEM_TITLES
from edgar_mcp.contexts.filings import EightKItem
from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import FilingDocument
from edgar_mcp.upstream import FilingIndex
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

_logger = logging.getLogger(__name__)
PAGE_CHARACTERS = 20_000
_MAX_MATCHES = 10
_EXCERPT_CHARACTERS = 300
# Shorter than this, an Item usually refers to another part of the filing; longer than the
# second, it holds its own content.
_REFERRING_CHARACTERS = 600
_POINTER_CHARACTERS = 1_500
_DATA_TYPES = ("EX-101", "GRAPHIC", "XML", "ZIP", "JSON")
# A straight or curly quote matches either, and a dash any dash or none, as filings vary.
_QUOTES = {"'": "['‘’]", "‘": "['‘’]", "’": "['‘’]", '"': '["“”]', "“": '["“”]', "”": '["“”]'}
_DASHES = frozenset("-‐‑–—")
_ANY_DASH = "[-‐‑–—]?+"
_ANNUAL_REPORT = re.compile(r"annual\s+report|exhibit\s+13", re.IGNORECASE)
_PROXY_STATEMENT = re.compile(r"proxy\s+statement", re.IGNORECASE)


class _Occurrence(BaseModel):
    section: Section
    page_offset: int
    excerpt: str


class _Found(BaseModel):
    """The first `_MAX_MATCHES` occurrences, and how many there are in all."""

    first: list[_Occurrence]
    total: int


async def get_filing(
    *,
    upstream: Upstream,
    persistence: Persistence,
    company: str,
    accession: str,
    section: str | None,
    document: str | None,
    find: str | None,
    cursor: str | None,
) -> GetFilingResult:
    """A filing's sections and documents, and a page of one, or where a phrase occurs."""
    pattern = _phrase_pattern(find) if find else None
    cik = await resolve_cik(upstream=upstream, company=company)
    try:
        index = (await upstream.filing_index(cik, accession)).value
    except UpstreamError as error:
        if error.status == 404:
            raise FilingNotFoundError(accession) from error
        raise
    # The SEC serves a filing under any company's folder, so the company must be a filer of it.
    filer = next((filer for filer in index.filers if filer.cik == cik), None)
    if filer is None:
        raise FilingNotFoundError(accession)
    position = decode_cursor(cursor, accession=accession) if cursor else None
    main = _main_document(index)
    # A note's page is the SEC's rendering beside the main document, which it belongs to, so a
    # note's cursor reads the main document whatever `document` says.
    if position is not None and is_note(position.section):
        target = main
    else:
        target = _document(index, position.file if position else document, main=main)
    reads_main = target.file == main.file
    parsed = await parsed_document(
        upstream=upstream,
        persistence=persistence,
        cik=cik,
        accession=accession,
        document=target,
        form=index.form if reads_main else None,
    )
    wanted = position.section if position else section or (WHOLE_DOCUMENT if document else None)
    statement_notes: list[Note] | None = []
    if reads_main:
        try:
            statement_notes = await filing_notes(
                upstream=upstream,
                persistence=persistence,
                cik=cik,
                accession=accession,
                form=index.form,
            )
        except UpstreamError as error:
            # The Items are in hand: only a note asked for needs the list.
            if is_note(wanted):
                raise
            # Not the error itself: its message can name the SEC URL, which holds the CIK.
            _logger.warning(
                "Answered a filing without its notes, which the SEC failed to list",
                extra={"status": error.status, "error": type(error).__name__},
            )
            statement_notes = None
    ticker = (await main_tickers(upstream=upstream)).get(cik)
    company_ref = CompanyRef(cik=cik, name=filer.name, ticker=ticker)
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
    filing = _filing_ref(index, company=company_ref, accession=accession, folder=folder, main=main)
    main_pages = _Pages(
        parsed=parsed,
        filing_title=filing.title,
        url=f"{folder}/{target.file}",
        target=target,
        main=main,
    )
    page_of = main_pages
    note = find_note(statement_notes or [], wanted) if wanted and is_note(wanted) else None
    read, read_file = parsed, target.file
    if note is not None:
        read = await read_note(upstream=upstream, cik=cik, accession=accession, note=note)
        read_file = note.file
        page_of = _Pages(
            parsed=read,
            filing_title=filing.title,
            url=f"{folder}/{note.file}",
            target=main,
            main=main,
        )
    chosen = (read.sections[0] if note else find_section(parsed, wanted)) if wanted else None
    pages: list[SectionText] = []
    next_cursor = None
    if chosen is not None:
        offset = position.offset if position else 0
        text = read.text(chosen)
        pages.append(
            SectionText(
                title=page_of.title(chosen, offset),
                section=chosen.section,
                text=text[offset : offset + PAGE_CHARACTERS],
                url=page_of.url(chosen, offset),
            )
        )
        if offset + PAGE_CHARACTERS < len(text):
            next_cursor = encode_cursor(
                Position(
                    accession=accession,
                    file=read_file,
                    section=chosen.section,
                    offset=offset + PAGE_CHARACTERS,
                )
            )
    searched = chosen if section and position is None else None
    missing = wanted is not None and chosen is None
    found = (
        _occurrences(read, pattern=pattern, within=searched)
        if pattern is not None and not missing
        else _Found(first=[], total=0)
    )
    return GetFilingResult(
        company=company_ref,
        filing=filing,
        sections=[
            *(
                SectionRef(
                    section=part.section, title=part.title, characters=main_pages.characters(part)
                )
                for part in parsed.listed()
            ),
            *(
                SectionRef(section=listed.section, title=listed.title, characters=None)
                for listed in statement_notes or []
            ),
        ],
        documents=[
            DocumentRef(
                file=doc.file,
                type=doc.type,
                description=doc.description,
                size_bytes=doc.size_bytes,
            )
            for doc in _listed(index)
            if _readable(doc)
        ],
        pages=pages,
        matches=[
            Match(
                title=page_of.title(occurrence.section, occurrence.page_offset),
                section=occurrence.section.section,
                excerpt=occurrence.excerpt,
                url=page_of.url(occurrence.section, occurrence.page_offset),
                cursor=encode_cursor(
                    Position(
                        accession=accession,
                        file=read_file,
                        section=occurrence.section.section,
                        offset=occurrence.page_offset,
                    )
                ),
            )
            for occurrence in found.first
        ],
        next_cursor=next_cursor,
        reason="section_not_found" if missing else None,
        notes=_notes(
            index=index,
            parsed=parsed,
            pages=main_pages,
            reads_main=reads_main,
            statement_notes=statement_notes,
            chosen=chosen,
            wanted=wanted,
            find=find,
            searched=searched,
            found=found.total,
            listed_only=wanted is None and not find,
        ),
    )


class _Pages:
    """Titles and links of a document's pages, a page being `PAGE_CHARACTERS` of a section."""

    def __init__(
        self,
        *,
        parsed: ParsedDocument,
        filing_title: str,
        url: str,
        target: FilingDocument,
        main: FilingDocument,
    ) -> None:
        self._parsed: ParsedDocument = parsed
        self._filing_title: str = filing_title
        self._url: str = url
        self._target: FilingDocument = target
        self._main: FilingDocument = main
        self._starts: list[int] = _line_starts(parsed.lines)

    def characters(self, section: Section) -> int:
        lines = sum(self._starts[end] - self._starts[start] for start, end in section.spans)
        return max(0, lines - 1)

    def title(self, section: Section, offset: int) -> str:
        count = max(1, -(-self.characters(section) // PAGE_CHARACTERS))
        words = self._words(section)
        if count == 1:
            return f"{self._filing_title}, {words}"
        return f"{self._filing_title}, {words}, page {offset // PAGE_CHARACTERS + 1} of {count}"

    def url(self, section: Section, offset: int) -> str:
        """The document's URL, at the last place it links to inside itself before the page."""
        line, span_start = self._line_at(section, offset)
        anchor = next(
            (
                anchor.id
                for anchor in reversed(self._parsed.anchors)
                if span_start <= anchor.line <= line
            ),
            None,
        )
        return f"{self._url}#{anchor}" if anchor else self._url

    def _line_at(self, section: Section, offset: int) -> tuple[int, int]:
        """The line at `offset` in `section`'s text, and the first line of the span holding it."""
        before = 0
        for start, end in section.spans:
            length = self._starts[end] - self._starts[start]
            if offset < before + length:
                return bisect_right(self._starts, self._starts[start] + offset - before) - 1, start
            before += length
        start, end = section.spans[-1]
        return max(start, end - 1), start

    def _words(self, section: Section) -> str:
        if self._target.file != self._main.file:
            return f"{self._target.type or 'document'} {self._target.file}"
        if is_note(section.section):
            # Not "Note N": the SEC's order is not always the filing's own numbering.
            return f"notes to the financial statements: {section.title}"
        if section.section == WHOLE_DOCUMENT:
            return "main document"
        codes = [code.removeprefix("II-") for code in (section.section, *section.also)]
        if len(codes) == 1:
            return f"Item {codes[0]} {section.title}"
        return f"Items {', '.join(codes[:-1])} and {codes[-1]} {section.title}"


def _occurrences(
    parsed: ParsedDocument, *, pattern: re.Pattern[str], within: Section | None
) -> _Found:
    """Where `pattern` occurs in `within`, or in the whole document under the Item holding it."""
    if within is not None:
        text = parsed.text(within)
        matches = pattern.finditer(text)
        first = [
            _Occurrence(
                section=within,
                page_offset=found.start() // PAGE_CHARACTERS * PAGE_CHARACTERS,
                excerpt=_excerpt(text, found.start()),
            )
            for found in islice(matches, _MAX_MATCHES)
        ]
        return _Found(first=first, total=len(first) + sum(1 for _ in matches))
    text = "\n".join(parsed.lines)
    starts = _line_starts(parsed.lines)
    spans = [
        (part, start, end, before)
        for part in parsed.sections
        for start, end, before in _spans_with_offsets(part, starts)
    ]
    matches = pattern.finditer(text)
    occurrences: list[_Occurrence] = []
    for found in islice(matches, _MAX_MATCHES):
        line = bisect_right(starts, found.start()) - 1
        holder, offset = next(
            (
                (part, before + found.start() - starts[start])
                for part, start, end, before in spans
                if start <= line < end
            ),
            (parsed.whole(), found.start()),
        )
        occurrences.append(
            _Occurrence(
                section=holder,
                page_offset=offset // PAGE_CHARACTERS * PAGE_CHARACTERS,
                excerpt=_excerpt(text, found.start()),
            )
        )
    return _Found(first=occurrences, total=len(occurrences) + sum(1 for _ in matches))


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    words = [
        "".join(
            _QUOTES.get(character) or (_ANY_DASH if character in _DASHES else re.escape(character))
            for character in word
        )
        for word in phrase.split()
    ]
    pattern = re.compile(r"\s+".join(words), re.IGNORECASE)
    if pattern.fullmatch(""):
        raise PhraseNotSearchableError
    return pattern


def _spans_with_offsets(section: Section, starts: list[int]) -> list[tuple[int, int, int]]:
    """Each span of `section`, with where it starts in the section's text."""
    lengths = [starts[end] - starts[start] for start, end in section.spans]
    return [
        (start, end, before)
        for (start, end), before in zip(section.spans, accumulate(lengths, initial=0), strict=False)
    ]


def _line_starts(lines: list[str]) -> list[int]:
    """Where each line starts in the lines joined by newlines, then where the text would end."""
    return list(accumulate((len(line) + 1 for line in lines), initial=0))


def _excerpt(text: str, at: int) -> str:
    start = max(0, at - _EXCERPT_CHARACTERS // 2)
    return text[start : start + _EXCERPT_CHARACTERS].replace("\n", " ")


def _readable(document: FilingDocument) -> bool:
    return (
        bool(document.type)
        and not document.type.startswith(_DATA_TYPES)
        and is_readable_file(document.file)
    )


def _listed(index: FilingIndex) -> list[FilingDocument]:
    """The index's documents, once per file name, keeping the row that has a size."""
    by_file: dict[str, FilingDocument] = {}
    for document in index.documents:
        kept = by_file.get(document.file)
        if kept is None or (kept.size_bytes is None and document.size_bytes is not None):
            by_file[document.file] = document
    return list(by_file.values())


def _main_document(index: FilingIndex) -> FilingDocument:
    for document in index.documents:
        if document.type == index.form:
            return document
    assert index.documents, "a filing index lists its documents"
    return index.documents[0]


def _document(index: FilingIndex, file: str | None, *, main: FilingDocument) -> FilingDocument:
    if file is None:
        return main
    for document in index.documents:
        if document.file.lower() == file.strip().lower():
            return document
    raise DocumentNotFoundError(file)


def _filing_ref(
    index: FilingIndex, *, company: CompanyRef, accession: str, folder: str, main: FilingDocument
) -> FilingRef:
    return FilingRef(
        title=f"{company.name} {index.form}, {index.filed.isoformat()}",
        accession=accession,
        form=index.form,
        filed=index.filed,
        period=index.period,
        items=[EightKItem(code=code, title=EIGHT_K_ITEM_TITLES.get(code)) for code in index.items],
        description=main.description,
        url=f"{folder}/{accession}-index.htm",
        document_url=f"{folder}/{main.file}",
    )


def _notes(
    *,
    index: FilingIndex,
    parsed: ParsedDocument,
    pages: _Pages,
    reads_main: bool,
    statement_notes: list[Note] | None,
    chosen: Section | None,
    wanted: str | None,
    find: str | None,
    searched: Section | None,
    found: int,
    listed_only: bool,
) -> list[str]:
    notes: list[str] = []
    releases = [doc.file for doc in index.documents if doc.type.startswith("EX-99")]
    if index.form.startswith("8-K") and releases:
        notes.append(
            f"This 8-K's announcement, such as a press release, is in {', '.join(releases)}: "
            "pass it as `document` to read it."
        )
    annual_reports = [doc.file for doc in index.documents if doc.type.startswith("EX-13")]
    if index.form.startswith("10-K") and annual_reports:
        notes.append(
            f"This 10-K's annual report, which its Items may point to, is filed as "
            f"{', '.join(annual_reports)}: pass it as `document` to read it."
        )
    if listed_only:
        notes.append("Pass a section, such as one listed in `sections`, to read it.")
    if listed_only and statement_notes:
        notes.append(
            "The `note:` sections are the notes to the financial statements, one at a time, "
            "numbered in the SEC's list of them, which may differ from the filing's own note "
            "numbers: cite a note by its title. The financial statements hold them all."
        )
    if statement_notes is None:
        notes.append(
            "The notes to the financial statements could not be listed this time; try again."
        )
    elif (
        reads_main
        and not statement_notes
        and lists_notes(index.form)
        and (listed_only or is_note(wanted))
    ):
        notes.append(
            "This filing lists no notes to the financial statements to read one at a time: an "
            "amendment may have none, and a filing from before about 2011 has no XBRL page for "
            "them. Use `find` to locate them in its documents."
        )
    if wanted and chosen is None:
        searched_nothing = ", so `find` searched nothing" if find else ""
        notes.append(
            f"No section '{wanted}' in this document{searched_nothing}; `sections` lists those "
            "it has."
        )
    if chosen is not None and not is_note(chosen.section):
        notes.extend(_section_notes(parsed, pages, chosen, annual_reports=annual_reports))
    if reads_main and not parsed.sections and index.form.startswith(("10-K", "10-Q", "8-K")):
        notes.append("Its Items could not be told apart, so it is read as one document.")
    left_out = sum(1 for doc in _listed(index) if not _readable(doc))
    if left_out:
        notes.append(
            f"{left_out} XBRL data, image and full-submission files are left out of `documents`."
        )
    if find and not (wanted and chosen is None):
        notes.extend(_find_notes(searched=searched, found=found))
    return notes


def _section_notes(
    parsed: ParsedDocument, pages: _Pages, chosen: Section, *, annual_reports: list[str]
) -> list[str]:
    if chosen.source == "reference":
        return [
            f"Item {chosen.section} points to another part of the filing: this section is its "
            "own text, then that part."
        ]
    if chosen.source == "index":
        return [
            "This filing gives its Items' pages in a cross-reference index: this section is the "
            f"pages it gives for Item {chosen.section}, which may also be another Item's."
        ]
    if chosen.section == WHOLE_DOCUMENT or pages.characters(chosen) > _POINTER_CHARACTERS:
        return []
    text = parsed.text(chosen)
    if len(text) >= _REFERRING_CHARACTERS and not refers_elsewhere(text):
        return []
    if annual_reports and _ANNUAL_REPORT.search(text):
        return [
            f"Item {chosen.section} points to the annual report, filed as "
            f"{', '.join(annual_reports)}: pass it as `document` and `find` the heading this "
            "Item names."
        ]
    if _PROXY_STATEMENT.search(text):
        return [
            f"Item {chosen.section} points to the proxy statement, a separate DEF 14A filing: "
            "list_filings finds it."
        ]
    others = [part for part in parsed.sections if part.section != chosen.section]
    longest = max(others, key=pages.characters, default=None)
    if longest is None:
        return []
    return [
        "This Item is short: it may point to another part of the filing. "
        f"Item {longest.section}, the longest section ({pages.characters(longest):,} "
        f"characters), may hold that part: use `find` with words from this Item, and pass "
        f"`section` {longest.section} to search only there."
    ]


def _find_notes(*, searched: Section | None, found: int) -> list[str]:
    where = f" in section {searched.section}" if searched else ""
    if found == 0:
        widen = ", or leave out `section` to search the whole document" if searched else ""
        return [
            f"Nothing matched{where}: try other words, such as a synonym or a shorter "
            f"phrase{widen}."
        ]
    if found > _MAX_MATCHES:
        narrow = (
            "a longer phrase narrows it"
            if searched
            else "pass `section` with `find` to search one section"
        )
        return [
            f"The phrase occurs {found} times{where}; the first {_MAX_MATCHES} are listed: "
            f"{narrow}."
        ]
    return []


class FilingNotFoundError(Exception):
    def __init__(self, accession: str) -> None:
        super().__init__(
            f"No filing {accession} for this company. Use list_filings to find its accession "
            "numbers; an accession is read under the company that filed it."
        )


class PhraseNotSearchableError(Exception):
    def __init__(self) -> None:
        super().__init__("`find` would match empty text: give a word with a letter or digit.")


class DocumentNotFoundError(Exception):
    def __init__(self, file: str) -> None:
        super().__init__(f"No document '{file}' in this filing: `documents` lists its files.")
