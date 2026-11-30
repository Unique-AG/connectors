import base64

import pytest

from edgar_mcp.contexts.documents.cursor import decode_cursor
from edgar_mcp.contexts.documents.cursor import encode_cursor
from edgar_mcp.contexts.documents.cursor import Position
from edgar_mcp.contexts.documents.text import html_lines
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


def test_reads_bytes_that_are_not_utf8() -> None:
    assert html_lines(b"<html><body><p>caf\xe9 \x92 \xae</p></body></html>") == ["caf� � �"]


def test_drops_the_sgml_wrapper_before_the_html() -> None:
    raw = b"<DOCUMENT><TYPE>EX-99.1<SEQUENCE>2<TEXT><HTML><body><p>Results</p></body></HTML>"

    assert html_lines(raw) == ["Results"]
