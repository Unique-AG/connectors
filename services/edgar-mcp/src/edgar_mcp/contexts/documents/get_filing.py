import re

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import main_tickers
from edgar_mcp.contexts.companies import resolve_cik
from edgar_mcp.contexts.documents.cursor import decode_cursor
from edgar_mcp.contexts.documents.cursor import encode_cursor
from edgar_mcp.contexts.documents.cursor import Position
from edgar_mcp.contexts.documents.models import DocumentRef
from edgar_mcp.contexts.documents.models import GetFilingResult
from edgar_mcp.contexts.documents.models import Match
from edgar_mcp.contexts.documents.models import SectionRef
from edgar_mcp.contexts.documents.models import SectionText
from edgar_mcp.contexts.documents.parsed import is_readable_file
from edgar_mcp.contexts.documents.parsed import parsed_sections
from edgar_mcp.contexts.documents.sections import find_section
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

PAGE_CHARACTERS = 20_000
_MAX_MATCHES = 10
_EXCERPT_CHARACTERS = 300
# Shorter than this, an Item usually refers to another part of the filing.
_REFERRING_CHARACTERS = 600
_DATA_TYPES = ("EX-101", "GRAPHIC", "XML", "ZIP", "JSON")
# A straight or curly quote matches either, and a dash any dash or none, as filings vary.
_QUOTES = {"'": "['‘’]", "‘": "['‘’]", "’": "['‘’]", '"': '["“”]', "“": '["“”]', "”": '["“”]'}
_DASHES = frozenset("-‐‑–—")
_ANY_DASH = "[-‐‑–—]?"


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
    reads_whole = position.section == WHOLE_DOCUMENT if position else document is not None
    main = _main_document(index)
    target = _document(index, position.file if position else document, main=main)
    sections = await parsed_sections(
        upstream=upstream,
        persistence=persistence,
        cik=cik,
        accession=accession,
        document=target,
        form=index.form if target.file == main.file and not reads_whole else None,
    )
    ticker = (await main_tickers(upstream=upstream)).get(cik)
    company_ref = CompanyRef(cik=cik, name=filer.name, ticker=ticker)
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
    filing = _filing_ref(index, company=company_ref, accession=accession, folder=folder, main=main)
    wanted = position.section if position else section or (WHOLE_DOCUMENT if document else None)
    chosen = find_section(sections, wanted) if wanted else None
    url = f"{folder}/{target.file}"

    def page_title(part: Section, offset: int) -> str:
        words = _section_words(part, target=target, main=main)
        pages = max(1, -(-len(part.text) // PAGE_CHARACTERS))
        number = offset // PAGE_CHARACTERS + 1
        return f"{filing.title}, {words}" + (f", page {number} of {pages}" if pages > 1 else "")

    pages: list[SectionText] = []
    next_cursor = None
    if chosen is not None:
        offset = position.offset if position else 0
        pages.append(
            SectionText(
                title=page_title(chosen, offset),
                section=chosen.section,
                text=chosen.text[offset : offset + PAGE_CHARACTERS],
                url=url,
            )
        )
        if offset + PAGE_CHARACTERS < len(chosen.text):
            next_cursor = encode_cursor(
                Position(
                    accession=accession,
                    file=target.file,
                    section=chosen.section,
                    offset=offset + PAGE_CHARACTERS,
                )
            )
    searched = chosen if section and position is None else None
    within = [searched] if searched else sections
    occurrences = _occurrences(within, phrase=find) if find else []
    matches = [
        Match(
            title=page_title(part, offset),
            section=part.section,
            excerpt=excerpt,
            url=url,
            cursor=encode_cursor(
                Position(accession=accession, file=target.file, section=part.section, offset=offset)
            ),
        )
        for part, offset, excerpt in occurrences[:_MAX_MATCHES]
    ]
    return GetFilingResult(
        company=company_ref,
        filing=filing,
        sections=[
            SectionRef(section=part.section, title=part.title, characters=len(part.text))
            for part in sections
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
        matches=matches,
        next_cursor=next_cursor,
        reason="section_not_found" if wanted and chosen is None else None,
        notes=_notes(
            index=index,
            sections=sections,
            chosen=chosen,
            wanted=wanted,
            find=find,
            searched=searched,
            found=len(occurrences),
            listed_only=wanted is None and not find,
        ),
    )


def _readable(document: FilingDocument) -> bool:
    """A text file of the filing that is not XBRL data, an image or the full submission."""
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


def _section_words(section: Section, *, target: FilingDocument, main: FilingDocument) -> str:
    if target.file != main.file:
        return f"{target.type or 'document'} {target.file}"
    if section.section == WHOLE_DOCUMENT:
        return "main document"
    return f"Item {section.section.removeprefix('II-')} {section.title}"


def _occurrences(sections: list[Section], *, phrase: str) -> list[tuple[Section, int, str]]:
    """Each place `phrase` occurs: its section, the offset of its page and an excerpt."""
    pattern = _phrase_pattern(phrase)
    found: list[tuple[Section, int, str]] = []
    for section in sections:
        for match in pattern.finditer(section.text):
            start = max(0, match.start() - _EXCERPT_CHARACTERS // 2)
            excerpt = section.text[start : start + _EXCERPT_CHARACTERS].replace("\n", " ")
            found.append((section, match.start() // PAGE_CHARACTERS * PAGE_CHARACTERS, excerpt))
    return found


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    words = [
        "".join(
            _QUOTES.get(character) or (_ANY_DASH if character in _DASHES else re.escape(character))
            for character in word
        )
        for word in phrase.split()
    ]
    return re.compile(r"\s+".join(words), re.IGNORECASE)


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


def _notes(
    *,
    index: FilingIndex,
    sections: list[Section],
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
    if listed_only:
        notes.append("Pass a section, such as one listed in `sections`, to read it.")
    if wanted and chosen is None:
        notes.append(f"No section '{wanted}' in this document; `sections` lists those it has.")
    if chosen is not None and len(chosen.text) < _REFERRING_CHARACTERS and len(sections) > 1:
        notes.append(
            "This Item is short: it may refer to another part of the filing. Use `find` with "
            "words from its text or title to read that part."
        )
    if (
        len(sections) == 1
        and sections[0].section == WHOLE_DOCUMENT
        and index.form.startswith(("10-K", "10-Q", "8-K"))
    ):
        notes.append("Its Items could not be told apart, so it is read as one document.")
    left_out = sum(1 for doc in _listed(index) if not _readable(doc))
    if left_out:
        notes.append(
            f"{left_out} XBRL data, image and full-submission files are left out of `documents`."
        )
    if find:
        notes.extend(_find_notes(searched=searched, found=found))
    return notes


class FilingNotFoundError(Exception):
    def __init__(self, accession: str) -> None:
        super().__init__(
            f"No filing {accession} for this company. Use list_filings to find its accession "
            "numbers; an accession is read under the company that filed it."
        )


class DocumentNotFoundError(Exception):
    def __init__(self, file: str) -> None:
        super().__init__(f"No document '{file}' in this filing: `documents` lists its files.")
