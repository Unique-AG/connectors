from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import GetInsiderTransactionsResult
from edgar_mcp.persistence import Persistence
from tests.conftest import CallTool
from tests.fake_ownership import APPLE_WITH_INSIDERS
from tests.fake_ownership import OWNERSHIP_PAGES
from tests.fake_sec import apple_submissions
from tests.fake_sec import FakeSec
from tests.offline_server import FakePacer

NEWEST_XML = "https://www.sec.gov/Archives/edgar/data/320193/000114036126045775/form4.xml"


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
    ]
    sale = result.transactions[1]
    assert sale.title == "Doe Jane, Form 4 filed 2026-11-25"
    assert (sale.insider, sale.insider_cik, sale.relationship) == ("Doe Jane", 9000001, "CFO")
    assert (sale.acquired, sale.direct, sale.owned_after) == (False, True, 5000)
    assert sale.url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000114036126045775/xslF345X06/form4.xml"
    )
    assert result.filings_read == 1


async def test_leaves_out_forms_where_the_company_is_the_insider(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2026-11-01")

    assert [row.accession for row in result.transactions] == [
        "0001140361-26-045775",
        "0001140361-26-045775",
        "0001140361-26-045700",
        "0001140361-26-045701",
    ]
    assert result.filings_read == 4
    assert result.next_cursor is None
    assert "1 of the filings read report Apple Inc. as the insider" in str(result.notes)


async def test_pages_through_filings_that_share_a_date_without_repeating_one(
    call_tool: CallTool,
) -> None:
    first = await read(call_tool, filings=2)
    assert first.next_cursor is not None
    second = await read(call_tool, filings=2, cursor=first.next_cursor)
    assert second.next_cursor is not None
    third = await read(call_tool, filings=2, cursor=second.next_cursor)

    accessions = [row.accession for page in (first, second, third) for row in page.transactions]
    assert list(dict.fromkeys(accessions)) == [
        "0001140361-26-045775",
        "0001140361-26-045700",
        "0001140361-26-045701",
    ]
    assert "The list is partial" in first.notes[0]
    assert third.filings_read == 1
    assert third.next_cursor is None
    assert "report holdings only" in str(third.notes)


async def test_reads_each_form_once(call_tool: CallTool, sec: FakeSec) -> None:
    await read(call_tool, filings=3)
    await read(call_tool, filings=3)

    assert sum(url.endswith("/form4.xml") for url in sec.urls()) == 3


async def test_answers_dates_without_forms_with_a_reason(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2026-11-26")

    assert result.transactions == []
    assert result.reason == "no_matching_filings"


async def test_counts_a_form_without_its_xml_as_unread(call_tool: CallTool, sec: FakeSec) -> None:
    del sec.pages[NEWEST_XML]

    result = await read(call_tool, filings=2)

    assert {row.accession for row in result.transactions} == {"0001140361-26-045700"}
    assert "1 of the filings read have no readable ownership XML" in str(result.notes)


async def test_counts_a_body_that_is_not_an_ownership_xml_as_unread_and_does_not_keep_it(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages[NEWEST_XML] = b"<html><body>Request rate exceeded</body></html>"

    first = await read(call_tool, filings=1)
    sec.pages |= OWNERSHIP_PAGES
    second = await read(call_tool, filings=1)

    assert first.transactions == []
    assert "1 of the filings read have no readable ownership XML" in str(first.notes)
    assert {row.accession for row in second.transactions} == {"0001140361-26-045775"}


async def test_counts_an_ownership_xml_it_cannot_parse_as_unread(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.pages[NEWEST_XML] = b"<ownershipDocument><issuer>"

    result = await read(call_tool, filings=2)

    assert {row.accession for row in result.transactions} == {"0001140361-26-045700"}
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


@pytest.mark.parametrize(
    ("company", "cursor"),
    [
        ("AAPL", "not-a-cursor"),
        ("MSFT", "MzIwMTkzfDIwMjYtMTEtMjB8MQ=="),
    ],
)
async def test_refuses_a_cursor_it_did_not_give_for_the_company(
    call_tool: CallTool, company: str, cursor: str
) -> None:
    with pytest.raises(ToolError, match="cursor"):
        await call_tool("get_insider_transactions", {"company": company, "cursor": cursor})
