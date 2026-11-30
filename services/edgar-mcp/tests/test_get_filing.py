from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import GetFilingResult
from tests.conftest import CallTool
from tests.fake_filings import EIGHT_K
from tests.fake_filings import RISK_SENTENCE
from tests.fake_filings import SCHEDULE_13G
from tests.fake_filings import TEN_K
from tests.fake_filings import TEN_K_WITH_ANNUAL_REPORT
from tests.fake_filings import TEN_Q
from tests.fake_sec import FakeSec


async def read(call_tool: CallTool, **arguments: object) -> GetFilingResult:
    result = await call_tool("get_filing", {"company": "AAPL", **arguments})
    return GetFilingResult.model_validate(result)


async def test_lists_the_items_from_the_body_not_the_table_of_contents(
    call_tool: CallTool,
) -> None:
    filing = await read(call_tool, accession=TEN_K)

    assert [(part.section, part.title) for part in filing.sections] == [
        ("1", "Business"),
        ("1A", "Risk Factors"),
        ("1B", "Unresolved Staff Comments"),
        (
            "7",
            "Management's Discussion and Analysis of Financial Condition and Results of Operations",
        ),
    ]
    assert (filing.sections[1].characters or 0) > len(RISK_SENTENCE) * 400
    assert filing.filing.title == "Apple Inc. 10-K, 2026-11-03"
    assert filing.pages == []


async def test_lists_the_readable_documents_and_says_what_it_left_out(
    call_tool: CallTool,
) -> None:
    filing = await read(call_tool, accession=TEN_K)

    assert [document.file for document in filing.documents] == [
        "aapl-20260926.htm",
        "a10-kexhibit21109262026.htm",
    ]
    assert "3 XBRL data, image and full-submission files are left out of `documents`." in (
        filing.notes
    )


async def test_reads_an_item_in_pages_that_continue_with_the_cursor(
    call_tool: CallTool,
) -> None:
    first = await read(call_tool, accession=TEN_K, section="1a")
    assert first.next_cursor is not None

    second = await read(call_tool, accession=TEN_K, cursor=first.next_cursor)

    [page_1], [page_2] = first.pages, second.pages
    assert page_1.title == "Apple Inc. 10-K, 2026-11-03, Item 1A Risk Factors, page 1 of 2"
    assert page_2.title == "Apple Inc. 10-K, 2026-11-03, Item 1A Risk Factors, page 2 of 2"
    assert page_1.text.startswith("Item 1A. Risk Factors")
    assert len(page_1.text) == 20_000
    assert page_2.section == "1A"
    assert second.next_cursor is None
    assert "hidden XBRL header" not in page_1.text
    assert page_1.url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm#risk"
    )


async def test_pages_join_into_the_whole_section(call_tool: CallTool) -> None:
    listing = await read(call_tool, accession=TEN_K)
    first = await read(call_tool, accession=TEN_K, section="1A")
    assert first.next_cursor is not None
    second = await read(call_tool, accession=TEN_K, cursor=first.next_cursor)

    whole = first.pages[0].text + second.pages[0].text
    [risk_factors] = [part for part in listing.sections if part.section == "1A"]
    assert len(whole) == risk_factors.characters
    assert whole.count(RISK_SENTENCE.strip()) == 420


async def test_keeps_a_repeated_page_header_inside_its_item(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=TEN_K, section="1A")
    assert filing.next_cursor is not None
    rest = await read(call_tool, accession=TEN_K, cursor=filing.next_cursor)

    assert "2026 Form 10-K | 12\nItem 1A." in rest.pages[0].text


async def test_reads_an_exhibit_by_its_file_name(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=TEN_K, document="a10-kexhibit21109262026.htm")

    [page] = filing.pages
    assert (
        page.text == "Subsidiaries of Apple Inc.\nApple Operations International Limited, Ireland"
    )
    assert page.title == "Apple Inc. 10-K, 2026-11-03, EX-21.1 a10-kexhibit21109262026.htm"


async def test_points_an_8_k_to_its_press_release(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=EIGHT_K)
    release = await read(call_tool, accession=EIGHT_K, document="a8-kex991.htm")

    assert [part.section for part in filing.sections] == ["2.02", "9.01"]
    assert [item.code for item in filing.filing.items] == ["2.02", "9.01"]
    assert filing.notes[0].startswith(
        "This 8-K's announcement, such as a press release, is in a8-kex991.htm"
    )
    assert [page.text for page in release.pages] == ["Apple reports fourth quarter results"]


async def test_finds_a_phrase_with_cursors_that_open_its_page(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=TEN_K, find="supply chain")

    assert len(filing.matches) == 10
    assert {match.section for match in filing.matches} == {"1A"}
    first = filing.matches[0]
    assert "Supply chain disruptions" in first.excerpt
    assert first.title == "Apple Inc. 10-K, 2026-11-03, Item 1A Risk Factors, page 1 of 2"
    assert first.url.endswith("/000032019326000026/aapl-20260926.htm#risk")
    opened = await read(call_tool, accession=TEN_K, cursor=filing.matches[-1].cursor)
    assert "Supply chain" in opened.pages[0].text


async def test_finds_a_phrase_typed_with_other_quotes_and_dashes(call_tool: CallTool) -> None:
    quoted = await read(call_tool, accession=TEN_K, find="Management's outlook")
    hyphenated = await read(call_tool, accession=TEN_K, find="non-interest income")

    assert [match.section for match in quoted.matches] == ["7"]
    assert [match.section for match in hyphenated.matches] == ["7"]
    assert "Management’s outlook for noninterest income" in quoted.matches[0].excerpt


async def test_searches_only_the_section_passed_with_find(call_tool: CallTool) -> None:
    within_risks = await read(call_tool, accession=TEN_K, section="1A", find="supply chain")
    within_mdna = await read(call_tool, accession=TEN_K, section="7", find="supply chain")

    assert {match.section for match in within_risks.matches} == {"1A"}
    assert "The phrase occurs 420 times in section 1A" in within_risks.notes[-1]
    assert within_mdna.matches == []
    assert within_mdna.notes[-1].startswith("Nothing matched in section 7")


async def test_says_so_when_a_phrase_is_nowhere(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=TEN_K, find="dividend reinvestment")

    assert filing.matches == []
    assert filing.notes[-1].startswith("Nothing matched: try other words")


async def test_finds_a_phrase_before_the_first_item(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=TEN_K, find="MD&A")

    [match] = filing.matches
    assert match.section == "document"
    opened = await read(call_tool, accession=TEN_K, cursor=match.cursor)
    assert "MD&A" in opened.pages[0].text


async def test_continues_the_main_document_opened_by_its_file_name(call_tool: CallTool) -> None:
    first = await read(call_tool, accession=TEN_K, document="aapl-20260926.htm")
    assert first.next_cursor is not None

    second = await read(call_tool, accession=TEN_K, cursor=first.next_cursor)

    [page] = second.pages
    assert page.section == "document"
    assert page.title == "Apple Inc. 10-K, 2026-11-03, main document, page 2 of 2"
    assert second.reason is None


async def test_finds_risk_factors_in_part_ii_of_a_10_q(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=TEN_Q, section="1A")

    assert [part.section for part in filing.sections] == ["2", "II-1A"]
    [page] = filing.pages
    assert page.section == "II-1A"
    assert page.title == "Apple Inc. 10-Q, 2026-07-31, Item 1A Risk Factors"


async def test_names_the_company_asked_about_when_another_filer_is_listed_first(
    call_tool: CallTool,
) -> None:
    filing = await read(call_tool, accession=SCHEDULE_13G)

    assert filing.company.name == "Apple Inc."
    assert filing.filing.title == "Apple Inc. SCHEDULE 13G, 2026-05-14"


async def test_points_an_item_to_the_annual_report_it_refers_to(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=TEN_K_WITH_ANNUAL_REPORT, section="7")

    assert filing.notes[-1] == (
        "Item 7 points to the annual report, filed as ex13.htm: pass it as `document` and "
        "`find` the heading this Item names."
    )


async def test_answers_a_missing_section_with_a_reason_not_an_error(call_tool: CallTool) -> None:
    filing = await read(call_tool, accession=TEN_K, section="9A")

    assert filing.reason == "section_not_found"
    assert filing.pages == []


async def test_searches_nothing_when_the_section_passed_with_find_is_missing(
    call_tool: CallTool,
) -> None:
    filing = await read(call_tool, accession=TEN_K, section="9A", find="supply chain")

    assert filing.reason == "section_not_found"
    assert filing.matches == []
    assert (
        "No section '9A' in this document, so `find` searched nothing; `sections` lists those "
        "it has."
    ) in filing.notes


async def test_parses_a_document_once(call_tool: CallTool, sec: FakeSec) -> None:
    await read(call_tool, accession=TEN_K, section="1A")
    await read(call_tool, accession=TEN_K, section="7")
    await read(call_tool, accession=TEN_K, find="sales")

    assert (
        sec.urls().count(
            "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm"
        )
        == 1
    )


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"company": "MSFT", "accession": TEN_K}, "No filing"),
        ({"company": "AAPL", "accession": "0000320193-26-999999"}, "No filing"),
        ({"company": "AAPL", "accession": TEN_K, "document": "missing.htm"}, "No document"),
        (
            {"company": "AAPL", "accession": TEN_K, "document": "aapl-20260926_g1.jpg"},
            "not a text document",
        ),
        ({"company": "AAPL", "accession": TEN_K, "cursor": "not-a-cursor"}, "cursor"),
        ({"company": "AAPL", "accession": TEN_K, "find": "--"}, "would match empty text"),
    ],
)
async def test_refuses_what_it_cannot_read(
    call_tool: CallTool, arguments: dict[str, object], message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        await call_tool("get_filing", arguments)
