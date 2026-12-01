import logging

from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import GetFilingResult
from tests.conftest import CallTool
from tests.fake_filings import EIGHT_K
from tests.fake_filings import TEN_K
from tests.fake_notes import FILING_SUMMARY
from tests.fake_notes import FOLDER
from tests.fake_notes import LEASE_SENTENCE
from tests.fake_notes import NOTE_PAGES
from tests.fake_notes import UNCATEGORIZED_FILING_SUMMARY
from tests.fake_sec import FakeSec


@pytest.fixture(autouse=True)
def notes(sec: FakeSec) -> None:
    sec.pages |= NOTE_PAGES


async def read(call_tool: CallTool, **arguments: object) -> GetFilingResult:
    result = await call_tool("get_filing", {"company": "AAPL", **arguments})
    return GetFilingResult.model_validate(result)


async def test_lists_the_notes_after_the_items_without_the_secs_own_disclosures(
    call_tool: CallTool,
) -> None:
    filing = await read(call_tool, accession=TEN_K)

    assert [(part.section, part.title, part.characters) for part in filing.sections[4:]] == [
        ("note:1", "Summary of Significant Accounting Policies", None),
        ("note:2", "Revenue", None),
        ("note:3", "Leases", None),
    ]
    assert "The `note:` sections are the notes to the financial statements" in str(filing.notes)


async def test_reads_a_note_in_pages_without_the_sec_wrapper(call_tool: CallTool) -> None:
    first = await read(call_tool, accession=TEN_K, section="Note:3")
    assert first.next_cursor is not None
    second = await read(call_tool, accession=TEN_K, cursor=first.next_cursor)

    [page] = first.pages
    assert page.title == (
        "Apple Inc. 10-K, 2026-11-03, notes to the financial statements: Leases, page 1 of 2"
    )
    assert page.text.startswith("Leases 12 Months Ended\nLeases The Company leases")
    assert "XBRL DOCUMENT" not in page.text
    assert page.url == f"{FOLDER}/R7.htm"
    [following] = second.pages
    assert following.section == "note:3"
    assert following.title.endswith("notes to the financial statements: Leases, page 2 of 2")
    assert len(page.text) + len(following.text) > len(LEASE_SENTENCE) * 400


async def test_continues_a_note_with_its_cursor_when_document_names_an_exhibit(
    call_tool: CallTool,
) -> None:
    first = await read(call_tool, accession=TEN_K, section="note:3")
    second = await read(
        call_tool,
        accession=TEN_K,
        document="a10-kexhibit21109262026.htm",
        cursor=first.next_cursor,
    )

    assert second.reason is None
    assert [page.section for page in second.pages] == ["note:3"]


async def test_answers_a_missing_note_with_a_reason(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=TEN_K, section="note:9")

    assert filing.reason == "section_not_found"
    assert filing.pages == []


async def test_lists_no_notes_for_a_form_without_financial_statements(
    call_tool: CallTool, sec: FakeSec
) -> None:
    filing = await read(call_tool, accession=EIGHT_K)

    assert not any(part.section.startswith("note:") for part in filing.sections)
    assert "notes to the financial statements" not in str(filing.notes)
    assert not any(url.endswith("FilingSummary.xml") for url in sec.urls())


async def test_asks_for_the_notes_of_a_filing_once(call_tool: CallTool, sec: FakeSec) -> None:
    del sec.pages[f"{FOLDER}/FilingSummary.xml"]

    await read(call_tool, accession=TEN_K)
    filing = await read(call_tool, accession=TEN_K, section="1A")

    assert not any(part.section.startswith("note:") for part in filing.sections)
    assert sec.urls().count(f"{FOLDER}/FilingSummary.xml") == 1


async def test_lists_the_items_when_the_notes_cannot_be_listed_and_lists_them_once_they_can(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages[f"{FOLDER}/FilingSummary.xml"] = b"<html><body>The SEC is busy.</body></html>"

    degraded = await read(call_tool, accession=TEN_K, section="1A")
    sec.pages[f"{FOLDER}/FilingSummary.xml"] = NOTE_PAGES[f"{FOLDER}/FilingSummary.xml"]
    recovered = await read(call_tool, accession=TEN_K)

    assert [page.section for page in degraded.pages] == ["1A"]
    assert not any(part.section.startswith("note:") for part in degraded.sections)
    assert "could not be listed this time; try again" in str(degraded.notes)
    assert [part.section for part in recovered.sections[4:]] == ["note:1", "note:2", "note:3"]
    assert sec.urls().count(f"{FOLDER}/FilingSummary.xml") == 2


async def test_logs_that_the_notes_could_not_be_listed_without_naming_the_filing(
    call_tool: CallTool, sec: FakeSec, caplog: pytest.LogCaptureFixture
) -> None:
    sec.pages[f"{FOLDER}/FilingSummary.xml"] = b"<html><body>The SEC is busy.</body></html>"
    caplog.set_level(logging.WARNING)
    caplog.set_level(logging.WARNING, logger="httpx2")

    await read(call_tool, accession=TEN_K, section="1A")

    warnings = [record for record in caplog.records if record.name.endswith("get_filing")]
    assert [record.getMessage() for record in warnings] == [
        "Answered a filing without its notes, which the SEC failed to list"
    ]
    logged = " ".join(caplog.handler.format(record) for record in caplog.records)
    assert FOLDER not in logged
    assert TEN_K not in logged


async def test_does_not_keep_a_summary_whole_at_its_edges_that_does_not_parse(
    call_tool: CallTool, sec: FakeSec
) -> None:
    summary = f"{FOLDER}/FilingSummary.xml"
    broken = FILING_SUMMARY.replace(b"</Report>", b"</Rep>", 1)
    assert broken.startswith(FILING_SUMMARY[:100]) and broken.endswith(b"</FilingSummary>")
    sec.pages[summary] = broken

    degraded = await read(call_tool, accession=TEN_K, section="1A")
    sec.pages[summary] = NOTE_PAGES[summary]
    recovered = await read(call_tool, accession=TEN_K)

    assert not any(part.section.startswith("note:") for part in degraded.sections)
    assert [part.section for part in recovered.sections[4:]] == ["note:1", "note:2", "note:3"]
    assert sec.urls().count(summary) == 2


async def test_fails_a_note_asked_for_when_the_notes_cannot_be_listed(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages[f"{FOLDER}/FilingSummary.xml"] = FILING_SUMMARY[:-100]

    with pytest.raises(ToolError, match="not a filing summary"):
        await read(call_tool, accession=TEN_K, section="note:1")


async def test_lists_the_notes_of_a_summary_without_categories(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages[f"{FOLDER}/FilingSummary.xml"] = UNCATEGORIZED_FILING_SUMMARY

    filing = await read(call_tool, accession=TEN_K)

    assert [(part.section, part.title) for part in filing.sections[4:]] == [
        ("note:1", "Summary of Significant Accounting Policies"),
        ("note:2", "Income Taxes"),
    ]


async def test_says_when_a_10_k_lists_no_notes(call_tool: CallTool, sec: FakeSec) -> None:
    del sec.pages[f"{FOLDER}/FilingSummary.xml"]

    listing = await read(call_tool, accession=TEN_K)
    asked = await read(call_tool, accession=TEN_K, section="note:1")

    assert "lists no notes to the financial statements" in str(listing.notes)
    assert asked.reason == "section_not_found"
    assert "lists no notes to the financial statements" in str(asked.notes)


async def test_finds_a_phrase_in_a_note_and_opens_its_page(call_tool: CallTool) -> None:
    found = await read(call_tool, accession=TEN_K, section="note:2", find="by category")
    [match] = found.matches
    opened = await read(call_tool, accession=TEN_K, cursor=match.cursor)

    assert match.section == "note:2"
    assert match.url == f"{FOLDER}/R6.htm"
    assert [page.title for page in opened.pages] == [
        "Apple Inc. 10-K, 2026-11-03, notes to the financial statements: Revenue"
    ]
