from fastmcp.exceptions import ToolError
import pytest

from tests.conftest import CallTool
from tests.fake_sec import FakeSec


def filings(result: dict[str, object]) -> list[dict[str, object]]:
    listed = result["filings"]
    assert isinstance(listed, list)
    return listed  # pyright: ignore[reportUnknownVariableType]


async def test_lists_8_ks_with_their_item_titles_and_links(call_tool: CallTool) -> None:
    result = await call_tool(
        "list_filings", {"company": "AAPL", "forms": ["8-K"], "since": "2026-01-01"}
    )

    assert filings(result)[1] == {
        "title": "Apple Inc. 8-K, 2026-11-02",
        "accession": "0000320193-26-000024",
        "form": "8-K",
        "filed": "2026-11-02",
        "period": "2026-11-02",
        "items": [
            {"code": "2.02", "title": "Results of Operations and Financial Condition"},
            {"code": "9.01", "title": "Financial Statements and Exhibits"},
        ],
        "description": "8-K",
        "url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/"
        "0000320193-26-000024-index.htm",
        "document_url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/"
        "aapl-20261102.htm",
    }
    assert [filing["filed"] for filing in filings(result)] == [
        "2026-11-09",
        "2026-11-02",
        "2026-04-20",
    ]


async def test_a_form_matches_its_amendments(call_tool: CallTool) -> None:
    result = await call_tool("list_filings", {"company": "320193", "forms": ["10-k"], "limit": 3})

    assert [filing["form"] for filing in filings(result)] == ["10-K", "10-K/A", "10-K"]


async def test_answers_a_form_never_filed_with_a_reason_and_the_forms_it_files(
    call_tool: CallTool,
) -> None:
    result = await call_tool("list_filings", {"company": "AAPL", "forms": ["20-F"]})

    assert filings(result) == []
    assert result["reason"] == "no_matching_filings"
    assert result["form_counts"] == {"8-K": 3, "10-K": 4, "4": 1, "10-Q": 1, "10-K/A": 1}
    assert "Apple Inc. has filed no 20-F" in str(result["notes"])


async def test_reads_older_filings_only_when_the_dates_reach_them(
    call_tool: CallTool, sec: FakeSec
) -> None:
    recent = await call_tool("list_filings", {"company": "AAPL", "since": "2026-01-01"})
    older = await call_tool(
        "list_filings", {"company": "AAPL", "forms": ["10-K"], "until": "2015-12-31"}
    )

    assert recent["next_cursor"] is None
    assert [filing["accession"] for filing in filings(older)] == [
        "0001193125-15-356351",
        "0001193125-14-383437",
    ]
    assert (
        sec.urls().count("https://data.sec.gov/submissions/CIK0000320193-submissions-001.json") == 1
    )


async def test_pages_on_from_the_last_filing_listed(call_tool: CallTool) -> None:
    first = await call_tool("list_filings", {"company": "AAPL", "limit": 2})
    second = await call_tool(
        "list_filings", {"company": "AAPL", "limit": 2, "cursor": first["next_cursor"]}
    )

    assert [filing["filed"] for filing in filings(first)] == ["2026-11-25", "2026-11-09"]
    assert [filing["filed"] for filing in filings(second)] == ["2026-11-03", "2026-11-02"]


async def test_reuses_the_filing_list_for_half_an_hour(call_tool: CallTool, sec: FakeSec) -> None:
    await call_tool("list_filings", {"company": "AAPL", "forms": ["8-K"]})
    await call_tool("list_filings", {"company": "AAPL", "forms": ["10-Q"]})

    assert sec.urls().count("https://data.sec.gov/submissions/CIK0000320193.json") == 1


@pytest.mark.parametrize("company", ["XYZQ", "9999999"])
async def test_points_an_unknown_company_to_find_company(call_tool: CallTool, company: str) -> None:
    with pytest.raises(ToolError, match="Use find_company"):
        await call_tool("list_filings", {"company": company})


def filing(accession: str, filed: str, form: str, *, items: str = "") -> tuple[str, ...]:
    return (accession, filed, filed, form, items, "doc.htm", form)


async def test_pages_through_filings_filed_on_the_same_day(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple(
        [
            filing("0000320193-26-000003", "2026-11-02", "8-K", items="8.01"),
            filing("0000320193-26-000002", "2026-11-02", "8-K", items="7.01"),
            filing("0000320193-26-000001", "2026-11-02", "8-K", items="2.02"),
        ]
    )

    first = await call_tool("list_filings", {"company": "AAPL", "limit": 2})
    second = await call_tool(
        "list_filings", {"company": "AAPL", "limit": 2, "cursor": first["next_cursor"]}
    )

    assert [listed["accession"] for listed in filings(first) + filings(second)] == [
        "0000320193-26-000003",
        "0000320193-26-000002",
        "0000320193-26-000001",
    ]
    assert second["next_cursor"] is None


async def test_gives_a_cursor_past_the_pages_read_when_none_of_them_matched(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple(
        [filing("0000320193-26-000001", "2026-11-02", "10-Q")],
        [
            [filing("0000320193-25-000004", "2025-11-02", "10-Q")],
            [filing("0000320193-24-000003", "2024-11-02", "10-Q")],
            [filing("0000320193-23-000002", "2023-11-02", "10-Q")],
            [filing("0000320193-22-000001", "2022-11-02", "20-F")],
        ],
    )

    first = await call_tool("list_filings", {"company": "AAPL", "forms": ["20-F"]})
    second = await call_tool(
        "list_filings", {"company": "AAPL", "forms": ["20-F"], "cursor": first["next_cursor"]}
    )

    assert filings(first) == []
    assert first["reason"] is None
    assert [listed["accession"] for listed in filings(second)] == ["0000320193-22-000001"]


async def test_moves_past_older_pages_the_cursor_skips_whole(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple(
        [filing("0000320193-26-000001", "2026-11-02", "10-Q")],
        [
            [
                filing("0000320193-20-000009", "2020-06-01", "8-K"),
                filing("0000320193-20-000008", "2020-06-01", "8-K"),
            ],
            [filing("0000320193-20-000007", "2020-06-01", "4")],
            [filing("0000320193-20-000006", "2020-06-01", "4")],
            [filing("0000320193-19-000005", "2019-06-01", "8-K")],
        ],
    )
    arguments = {"company": "AAPL", "forms": ["8-K"], "limit": 1}

    listed: list[object] = []
    cursor = None
    for _ in range(4):
        result = await call_tool("list_filings", {**arguments, "cursor": cursor})
        listed += [filing["accession"] for filing in filings(result)]
        if (cursor := result["next_cursor"]) is None:
            break

    assert cursor is None
    assert listed == ["0000320193-20-000009", "0000320193-20-000008", "0000320193-19-000005"]


async def test_refuses_a_cursor_it_did_not_make(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="Invalid cursor"):
        await call_tool("list_filings", {"company": "AAPL", "cursor": "not-a-cursor"})


async def test_an_amended_form_lists_only_amendments_and_counts_as_filed(
    call_tool: CallTool,
) -> None:
    result = await call_tool("list_filings", {"company": "AAPL", "forms": ["10-K/A"]})

    assert [listed["form"] for listed in filings(result)] == ["10-K/A"]
    assert "has filed no" not in str(result["notes"])


async def test_lists_a_renamed_form_under_either_name(call_tool: CallTool, sec: FakeSec) -> None:
    sec.serve_apple(
        [
            filing("0000320193-26-000002", "2026-02-12", "SCHEDULE 13G/A"),
            filing("0000320193-24-000001", "2024-02-13", "SC 13G/A"),
        ]
    )

    result = await call_tool("list_filings", {"company": "AAPL", "forms": ["SC 13G"]})

    assert [listed["form"] for listed in filings(result)] == ["SCHEDULE 13G/A", "SC 13G/A"]


async def test_gives_items_to_8_ks_only_and_no_title_to_an_old_item(
    call_tool: CallTool, sec: FakeSec
) -> None:
    sec.serve_apple(
        [
            filing("0000320193-26-000002", "2026-02-12", "D", items="06b,3C"),
            filing("0000320193-03-000001", "2003-04-16", "8-K", items="5,7"),
        ]
    )

    result = await call_tool("list_filings", {"company": "AAPL"})

    assert [listed["items"] for listed in filings(result)] == [
        [],
        [{"code": "5", "title": None}, {"code": "7", "title": None}],
    ]


async def test_keeps_an_absence_to_the_filings_read_when_older_ones_were_left_out(
    call_tool: CallTool,
) -> None:
    result = await call_tool(
        "list_filings", {"company": "AAPL", "forms": ["20-F"], "since": "2026-01-01"}
    )

    assert result["notes"] == [
        "form_counts covers the filings since 2025-10-31; the company has older ones. Pass a "
        "`since` and an `until` before that day to read further back.",
        "Apple Inc. has filed no 20-F in the filings read. form_counts lists the forms it has "
        "filed.",
    ]


async def test_lists_a_fund_s_filings_by_its_ticker(call_tool: CallTool) -> None:
    result = await call_tool("list_filings", {"company": "VTSAX"})

    assert result["company"] == {"cik": 36405, "name": "VANGUARD INDEX FUNDS", "ticker": None}


async def test_answers_before_the_hub_gives_up_when_the_sec_is_slow(
    call_tool: CallTool, sec: FakeSec, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("edgar_mcp.mcp.middleware._TOOL_CALL_SECONDS", 0.2)
    sec.delay_seconds = 5

    with pytest.raises(ToolError, match="did not answer in the time this call has"):
        await call_tool("list_filings", {"company": "AAPL"})
