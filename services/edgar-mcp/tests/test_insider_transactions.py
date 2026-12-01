from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import GetInsiderTransactionsResult
from edgar_mcp.persistence import Persistence
from tests.conftest import CallTool
from tests.fake_ownership import APPLE_WITH_INSIDERS
from tests.fake_ownership import CFO
from tests.fake_ownership import insider_filing_row
from tests.fake_ownership import OWNERSHIP_PAGES
from tests.fake_ownership import ownership_url
from tests.fake_ownership import ownership_xml
from tests.fake_ownership import stock_row
from tests.fake_sec import apple_submissions
from tests.fake_sec import FakeSec
from tests.offline_server import FakePacer

NEWEST = "0001140361-26-045775"
JOINT = "0001140361-26-045700"
AMENDMENT = "0001140361-26-045701"


@pytest.fixture(autouse=True)
def insiders(sec: FakeSec) -> None:
    sec.answers["https://data.sec.gov/submissions/CIK0000320193.json"] = lambda: apple_submissions(
        APPLE_WITH_INSIDERS
    )
    sec.pages |= OWNERSHIP_PAGES


async def read(call_tool: CallTool, **arguments: object) -> GetInsiderTransactionsResult:
    result = await call_tool("get_insider_transactions", {"company": "AAPL", **arguments})
    return GetInsiderTransactionsResult.model_validate(result)


async def test_reads_each_transaction_with_its_meaning_and_link(call_tool: CallTool) -> None:
    result = await read(call_tool, filings=1)

    assert [(row.code, row.code_meaning, row.shares, row.price) for row in result.transactions] == [
        ("M", "Exercise or conversion of an option or other derivative", 1000, 0),
        ("S", "Open-market or private sale", 400, 251.5),
        ("M", "Exercise or conversion of an option or other derivative", 1000, 0),
    ]
    sale = result.transactions[1]
    assert sale.title == "Doe Jane: S 400 sh on 2026-11-21, Form 4 filed 2026-11-25"
    assert (sale.acquired, sale.direct, sale.owned_after) == (False, True, 5000)
    assert sale.url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000114036126045775/xslF345X06/form4.xml"
    )
    assert result.filings_read == 1


async def test_gives_a_derivative_its_exercise_price_and_underlying_shares(
    call_tool: CallTool,
) -> None:
    result = await read(call_tool, filings=1)

    option = result.transactions[2]
    assert (option.derivative, option.exercise_price, option.underlying_shares) == (
        True,
        112.25,
        1000,
    )
    assert (
        option.title == "Doe Jane: M 1,000 sh on 2026-11-21 (derivative), Form 4 filed 2026-11-25"
    )
    assert [row.exercise_price for row in result.transactions[:2]] == [None, None]


async def test_gives_footnote_ids_per_row_and_their_texts_once_per_filing(
    call_tool: CallTool,
) -> None:
    result = await read(call_tool, filings=1)

    assert [row.footnotes for row in result.transactions] == [[], ["F1"], []]
    (filing,) = result.filings
    assert filing.footnotes == {
        "F1": "A weighted average price; the shares sold at $251.00 to $252.10."
    }
    assert filing.under_10b5_1_plan is True


async def test_says_holdings_are_left_out_of_what_is_held_after(call_tool: CallTool) -> None:
    result = await read(call_tool, filings=1)

    assert "1 holdings, positions reported without a transaction" in str(result.notes)


async def test_names_every_insider_of_a_joint_filing(call_tool: CallTool) -> None:
    result = await read(call_tool, filings=2)

    joint = next(filing for filing in result.filings if filing.accession == JOINT)
    assert [(insider.cik, insider.name, insider.relationship) for insider in joint.insiders] == [
        (9000002, "Roe Richard", "Director"),
        (9000003, "Roe Family Trust", "10% owner"),
    ]
    gift = next(row for row in result.transactions if row.accession == JOINT)
    assert gift.title.startswith("Roe Richard and Roe Family Trust: G 250 sh")


async def test_links_an_amendment_to_the_form_it_amends(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2026-11-20", until="2026-11-20")

    amendment = next(filing for filing in result.filings if filing.accession == AMENDMENT)
    assert amendment.amends_filed is not None
    assert amendment.amends_filed.isoformat() == "2026-11-19"
    assert amendment.remarks == "Filed to correct the number of shares purchased."
    assert [row.amends_filed for row in result.transactions if row.accession == AMENDMENT] == [
        amendment.amends_filed
    ]
    assert [row.amends_filed for row in result.transactions if row.accession == JOINT] == [None]
    assert "An amendment replaces the rows it restates" in str(result.notes)


async def test_leaves_out_forms_where_the_company_is_the_insider(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2026-11-01")

    assert [filing.accession for filing in result.filings] == [NEWEST, JOINT, AMENDMENT]
    assert result.filings_read == 4
    assert result.next_cursor is None
    assert "1 of the filings read report Apple Inc. as the insider" in str(result.notes)


async def test_pages_through_filings_that_share_a_date_without_repeating_one(
    call_tool: CallTool,
) -> None:
    pages: list[GetInsiderTransactionsResult] = []
    cursor = None
    for _ in range(4):
        pages.append(page := await read(call_tool, filings=2, cursor=cursor))
        if (cursor := page.next_cursor) is None:
            break

    assert cursor is None
    assert [filing.accession for page in pages for filing in page.filings] == [
        NEWEST,
        JOINT,
        AMENDMENT,
        "0001140361-26-040000",
    ]
    assert "The list is partial" in pages[0].notes[0]
    assert "report holdings only" in str(pages[-1].notes)


async def test_counts_the_matching_filings_as_a_lower_bound_when_pages_were_not_read(
    call_tool: CallTool,
) -> None:
    result = await read(call_tool, filings=2)

    assert result.filings_matching == 5
    assert "At least 5 Form 3, 4 and 5 filings match" in str(result.notes)


async def test_counts_the_matching_filings_in_the_dates_asked(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2026-11-20", until="2026-11-20", filings=1)

    assert result.filings_matching == 2
    assert result.next_cursor is not None
    assert "At least" not in str(result.notes)


async def test_gives_a_cursor_past_the_pages_read_when_none_of_them_hold_a_form(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple(
        [("0000320193-26-000001", "2026-11-02", "2026-09-26", "10-Q", "", "q.htm", "")],
        [
            [("0000320193-25-000004", "2025-11-02", "2025-09-26", "10-Q", "", "q.htm", "")],
            [("0000320193-24-000003", "2024-11-02", "2024-09-26", "10-Q", "", "q.htm", "")],
            [("0000320193-23-000002", "2023-11-02", "2023-09-26", "10-Q", "", "q.htm", "")],
            [insider_filing_row(NEWEST, "2022-11-02", "4")],
        ],
    )

    first = await read(call_tool)
    second = await read(call_tool, cursor=first.next_cursor)

    assert (first.transactions, first.reason) == ([], None)
    assert "Older ones were not read" in str(first.notes)
    assert [filing.accession for filing in second.filings] == [NEWEST]


async def test_stops_at_the_last_whole_filing_under_the_size_cap(
    call_tool: CallTool, sec: FakeSec
) -> None:
    accessions = [f"0001140361-26-0500{number:02}" for number in range(3)]
    sec.serve_apple([insider_filing_row(accession, "2026-11-25", "4") for accession in accessions])
    sales = [stock_row("2026-11-21", "S", "10", price="250", acquired="D", footnotes=("F1",))] * 50
    for accession in accessions:
        sec.pages[ownership_url(accession)] = ownership_xml(
            form="4", owners=[CFO], rows=sales, footnotes={"F1": "Sold under a plan."}
        )

    first = await read(call_tool)
    second = await read(call_tool, cursor=first.next_cursor)

    assert [filing.accession for filing in first.filings] == accessions[:2]
    assert "stops after 2 of the 3 filings read" in str(first.notes)
    assert [filing.accession for filing in second.filings] == accessions[2:]
    assert second.next_cursor is None
    titles = [(row.title, row.url) for row in first.transactions]
    assert len(set(titles)) == len(titles) == 100


async def test_keeps_the_whole_answer_under_the_size_cap_not_only_its_rows(
    call_tool: CallTool, sec: FakeSec
) -> None:
    accessions = [f"0001140361-26-0500{number:02}" for number in range(2)]
    sec.serve_apple([insider_filing_row(accession, "2026-11-25", "4") for accession in accessions])
    # Two forms whose rows fit under 80 kB, and whose whole answer, with notes and titles, does not.
    rows = [stock_row("2026-11-21", "S", "10", price="250", acquired="D", footnotes=("F1",))] * 71
    for accession in accessions:
        sec.pages[ownership_url(accession)] = ownership_xml(
            form="4", owners=[CFO], rows=rows, footnotes={"F1": "Sold under a plan."}
        )

    result = await read(call_tool)

    assert len(result.model_dump_json().encode()) <= 80_000
    assert [filing.accession for filing in result.filings] == accessions[:1]
    assert result.next_cursor is not None


async def test_measures_the_size_cap_in_bytes_not_characters(
    call_tool: CallTool, sec: FakeSec
) -> None:
    accessions = [f"0001140361-26-0500{number:02}" for number in range(2)]
    sec.serve_apple([insider_filing_row(accession, "2026-11-25", "4") for accession in accessions])
    # Two forms of 20,000 characters each, 60,000 bytes in UTF-8.
    rows = [stock_row("2026-11-21", "S", "10", price="250", acquired="D", footnotes=("F1",))]
    for accession in accessions:
        sec.pages[ownership_url(accession)] = ownership_xml(
            form="4", owners=[CFO], rows=rows, footnotes={"F1": "\u20ac" * 20_000}
        )

    result = await read(call_tool)

    assert len(result.model_dump_json().encode()) <= 80_000
    assert [filing.accession for filing in result.filings] == accessions[:1]
    assert result.next_cursor is not None


async def test_reads_each_form_once(call_tool: CallTool, sec: FakeSec) -> None:
    await read(call_tool, filings=3)
    await read(call_tool, filings=3)

    assert sum(url.endswith("/form4.xml") for url in sec.urls()) == 3


async def test_answers_dates_without_forms_with_a_reason(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2026-11-26")

    assert result.transactions == []
    assert result.reason == "no_matching_filings"


async def test_counts_a_form_without_its_xml_as_unread(call_tool: CallTool, sec: FakeSec) -> None:
    del sec.pages[ownership_url(NEWEST)]

    result = await read(call_tool, filings=2)

    assert [filing.accession for filing in result.filings] == [JOINT]
    assert "1 of the filings read have no readable ownership XML" in str(result.notes)


async def test_counts_a_body_that_is_not_an_ownership_xml_as_unread_and_does_not_keep_it(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages[ownership_url(NEWEST)] = b"<html><body>Request rate exceeded</body></html>"

    first = await read(call_tool, filings=1)
    sec.pages |= OWNERSHIP_PAGES
    second = await read(call_tool, filings=1)

    assert first.transactions == []
    assert "1 of the filings read have no readable ownership XML" in str(first.notes)
    assert [filing.accession for filing in second.filings] == [NEWEST]


async def test_fails_on_the_sec_s_rate_limit_page_rather_than_skipping_the_form(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages[ownership_url(NEWEST)] = (
        b"<html><body><h1>Your Request Originates from an Undeclared Automated Tool</h1>"
        b"<p>Request Rate Threshold Exceeded</p></body></html>"
    )

    with pytest.raises(ToolError, match="an error, not the ownership XML"):
        await read(call_tool, filings=1)


async def test_counts_an_ownership_xml_it_cannot_parse_as_unread(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages[ownership_url(NEWEST)] = b"<ownershipDocument><issuer>"

    result = await read(call_tool, filings=2)

    assert [filing.accession for filing in result.filings] == [JOINT]
    assert "1 of the filings read have no readable ownership XML" in str(result.notes)


async def test_says_the_sec_is_busy_when_a_form_cannot_be_read(
    call_tool: CallTool, persistence: Persistence
) -> None:
    await read(call_tool, filings=1)
    pacer = persistence.pacer
    assert isinstance(pacer, FakePacer)
    pacer.busy_for = 5

    with pytest.raises(ToolError, match="busy"):
        await read(call_tool, filings=2)


async def test_refuses_a_cursor_it_did_not_give(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="Invalid cursor"):
        await read(call_tool, cursor="not-a-cursor")
