import base64
import time

import pytest

from edgar_mcp.contexts.documents.cursor import decode_cursor
from edgar_mcp.contexts.documents.cursor import encode_cursor
from edgar_mcp.contexts.documents.cursor import Position
from edgar_mcp.contexts.documents.get_filing import _phrase_pattern
from edgar_mcp.contexts.documents.sections import find_section
from edgar_mcp.contexts.documents.sections import ParsedDocument
from edgar_mcp.contexts.documents.sections import split_document
from edgar_mcp.contexts.documents.text import html_lines
from edgar_mcp.contexts.documents.text import text_lines
from edgar_mcp.contexts.filings import InvalidCursorError
from edgar_mcp.upstream.filing_index import parse_filing_index
from tests.fake_filings import index_page


@pytest.mark.parametrize("form", ["DEF 14A", "SCHEDULE 13G", "10-K"])
def test_reads_a_form_of_several_words_whole(form: str) -> None:
    page = index_page(
        form=form,
        filed="2026-04-06",
        period="2026-04-06",
        items="",
        rows=[("main.htm", form, "Main")],
    )

    assert parse_filing_index(page).form == form


@pytest.mark.parametrize("offset", ["²", "١٢", "-1", ""])
def test_refuses_an_offset_that_is_not_ascii_digits(offset: str) -> None:
    forged = base64.urlsafe_b64encode(f"a|f.htm|1|{offset}".encode()).decode()

    with pytest.raises(InvalidCursorError):
        decode_cursor(forged, accession="a")


def test_round_trips_a_cursor() -> None:
    position = Position(accession="a", file="f.htm", section="1", offset=20000)

    assert decode_cursor(encode_cursor(position), accession="a") == position


def test_reads_a_document_that_is_not_utf8_as_windows_1252() -> None:
    raw = b"<html><body><p>the company\x92s caf\xe9 \xae</p></body></html>"

    assert html_lines(raw).lines == ["the company\u2019s caf\xe9 \xae"]


def test_reads_a_text_document_that_is_not_utf8_as_windows_1252() -> None:
    assert text_lines(b"the company\x92s\n").lines == ["the company\u2019s"]


def test_reads_utf8_as_utf8() -> None:
    assert html_lines("<p>café ’</p>".encode()).lines == ["café ’"]


@pytest.mark.parametrize(
    "style",
    [
        "display:none",
        "DISPLAY: NONE",
        "color: red; display :  none !important",
        "display:none; /* display:block */",
        "display:none; display:bogus",
    ],
)
def test_drops_hidden_content_however_its_style_is_written(style: str) -> None:
    raw = f'<p>shown</p><div style="{style}">dei:EntityCentralIndexKey</div>'.encode()

    assert html_lines(raw).lines == ["shown"]


@pytest.mark.parametrize(
    "style",
    [
        "display: block",
        "display:none-ish",
        "display : none; display: block",
        "display: block !important; display: none",
        "display: n/**/one",
    ],
)
def test_keeps_content_whose_winning_display_is_not_none(style: str) -> None:
    raw = f'<div style="{style}">shown</div>'.encode()

    assert html_lines(raw).lines == ["shown"]


def test_ends_the_line_before_a_nested_block() -> None:
    raw = b"<div>Overview<p>Revenue increased.</p>Outlook</div>"

    assert html_lines(raw).lines == ["Overview", "Revenue increased.", "Outlook"]


def test_drops_the_sgml_wrapper_before_the_html() -> None:
    raw = b"<DOCUMENT><TYPE>EX-99.1<SEQUENCE>2<TEXT><HTML><body><p>Results</p></body></HTML>"

    assert html_lines(raw).lines == ["Results"]


@pytest.mark.parametrize(
    "style",
    ["page-break-before:always", "PAGE-BREAK-BEFORE: always", "break-before: page"],
)
def test_starts_a_page_at_an_element_that_breaks_before_itself(style: str) -> None:
    raw = f'<html><body><p>One</p><p>1</p><p style="{style}">Two</p><p>2</p></body></html>'

    assert html_lines(raw.encode()).page_starts == [2]


def test_ends_a_page_after_an_element_whose_break_style_is_upper_case() -> None:
    raw = b'<html><body><p>One</p><p style="PAGE-BREAK-AFTER:ALWAYS">1</p><p>Two</p></body></html>'

    assert html_lines(raw).page_starts == [2]


def test_reads_html_nested_deeper_than_the_recursion_limit() -> None:
    raw = b"<html><body>" + b"<font>" * 5_000 + b"<p>Deep</p></body></html>"

    assert html_lines(raw).lines == ["Deep"]


def test_matches_a_phrase_of_many_dashes_against_a_run_of_hyphens_without_backtracking() -> None:
    started = time.monotonic()

    found = _phrase_pattern("a" + "-" * 40 + "z").search("a" + "-" * 30 + "b")

    assert found is None
    assert time.monotonic() - started < 1


def _ten_k(raw: bytes) -> ParsedDocument:
    return split_document(html_lines(raw), form="10-K")


def _texts(parsed: ParsedDocument) -> dict[str, str]:
    return {section.section: parsed.text(section) for section in parsed.sections}


def _printed(pages: list[str]) -> bytes:
    """A document of printed pages, each ending with its page number and a page break."""
    body = "".join(
        f'<div>{page}<p>{number}</p></div><div style="page-break-after:always"></div>'
        for number, page in enumerate(pages, start=1)
    )
    return f"<html><body>{body}</body></html>".encode()


_FILLER = ["<p>Supplemental information.</p>"] * 3


def test_reads_a_heading_for_several_items_as_one_section_under_each() -> None:
    parsed = _ten_k(
        b"<html><body><p>Items 1 and 2. Business and Properties</p><p>We drill wells.</p>"
        b"<p>Item 1A. Risk Factors</p><p>Oil prices fall.</p></body></html>"
    )

    [combined, risks] = parsed.sections
    assert (combined.section, combined.also, combined.title) == (
        "1",
        ["2"],
        "Business and Properties",
    )
    assert find_section(parsed, "2") == combined
    assert parsed.text(risks) == "Item 1A. Risk Factors\nOil prices fall."


def test_keeps_items_that_a_page_header_names_together_apart() -> None:
    parsed = _ten_k(
        b"<html><body><p>Item 2, 3, 4</p><p>ITEM 2. PROPERTIES</p><p>Offices.</p>"
        b"<p>ITEM 3. LEGAL PROCEEDINGS</p><p>None.</p><p>ITEM 4. MINE SAFETY DISCLOSURES</p>"
        b"<p>Not applicable.</p></body></html>"
    )

    assert [(section.section, section.also) for section in parsed.sections] == [
        ("2", []),
        ("3", []),
        ("4", []),
    ]


def test_finds_items_by_the_table_of_contents_when_the_body_never_says_item() -> None:
    parsed = _ten_k(
        b'<html><body><table><tr><td><a href="#b">Business</a></td><td>I</td><td>1</td>'
        b'<td>3</td></tr><tr><td><a href="#o">Overview</a></td><td></td><td></td><td>3</td>'
        b'</tr><tr><td><a href="#r">Risk Factors</a></td><td></td><td>1A</td><td>5</td></tr>'
        b'</table><p id="b">Business</p><p>We lend.</p><p id="o">Overview</p><p>Deposits.</p>'
        b'<p id="r">Risk Factors</p><p>Credit risk.</p></body></html>'
    )

    assert [(section.section, section.title) for section in parsed.sections] == [
        ("1", "Business"),
        ("1A", "Risk Factors"),
    ]
    assert _texts(parsed)["1"] == "Business\nWe lend.\nOverview\nDeposits."


def test_reads_an_item_that_points_to_pages_as_those_pages() -> None:
    parsed = _ten_k(
        _printed(
            [
                "<p>Item 1. Business</p><p>We refine oil.</p>",
                "<p>Item 7. Management's Discussion and Analysis</p><p>Reference is made to "
                "the Financial Section of this report on pages 4 through 5.</p>",
                "<p>Item 16. Form 10-K Summary</p><p>None.</p>",
                "<p>FINANCIAL SECTION</p><p>Earnings rose on higher margins.</p>",
                "<p>Liquidity stayed strong.</p>",
                *_FILLER * 3,
            ]
        )
    )

    texts = _texts(parsed)
    assert parsed.sections[1].source == "reference"
    assert "Reference is made to" in texts["7"]
    assert "Earnings rose on higher margins.\n4\nLiquidity stayed strong." in texts["7"]
    assert "Earnings rose" not in texts["16"]


def test_reads_items_where_the_cross_reference_index_puts_them() -> None:
    parsed = _ten_k(
        _printed(
            [
                "<p>Annual report of a bank.</p>",
                "<p>Our business is lending.</p>",
                "<p>Credit risk can rise.</p>",
                "<p>Management's discussion and analysis</p><p>Net interest income grew.</p>",
                "<p>Consolidated balance sheet</p>",
                *_FILLER * 3,
                "<p>FORM 10-K CROSS-REFERENCE INDEX</p><table>"
                "<tr><td>Item 1.</td><td>Business</td><td>2</td></tr>"
                "<tr><td>Item 1A.</td><td>Risk Factors</td><td>3</td></tr>"
                "<tr><td>Item 7.</td><td>Management's Discussion and Analysis</td><td>4</td></tr>"
                "<tr><td>Item 8.</td><td>Financial Statements</td><td>5</td></tr></table>",
            ]
        )
    )

    texts = _texts(parsed)
    assert list(texts) == ["1", "1A", "7", "8"]
    assert {section.source for section in parsed.sections} == {"index"}
    assert texts["7"].startswith("Management's discussion and analysis\nNet interest income")
    assert texts["8"] == "Consolidated balance sheet\n5"
