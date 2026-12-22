from fastmcp.exceptions import ToolError
import pytest

from edgar_mcp.contexts import GetBeneficialOwnersResult
from tests.conftest import CallTool
from tests.fake_holders import APPLE_ARCHIVE
from tests.fake_holders import free_text_index
from tests.fake_holders import HOLDER_FILINGS
from tests.fake_holders import pages
from tests.fake_holders import schedule_13g
from tests.fake_holders import STRUCTURED
from tests.fake_holders import with_holders
from tests.fake_sec import FakeSec

type Filing = tuple[str, str, str, str, str, bytes]


def serve(sec: FakeSec, filings: list[Filing]) -> None:
    sec.serve_apple(with_holders(filings))
    sec.pages |= pages(filings)


def holder_13g(
    number: int,
    filed: str,
    *,
    name: str = "Example Fund",
    persons: list[tuple[str, str, str]] | None = None,
    total: tuple[str, str] | None = None,
    security: str = "Common Stock",
) -> Filing:
    """A Schedule 13G about Apple by holder `number`: `name` holding 6%, unless `persons`."""
    filer = f"{9200000 + number:010}"
    return (
        f"{filer}-26-{filed.replace('-', '')[2:]}",
        filed,
        "SCHEDULE 13G",
        STRUCTURED,
        "primary_doc.xml",
        schedule_13g(
            filer=filer, persons=persons or [(name, "1000", "6")], total=total, security=security
        ),
    )


@pytest.fixture(autouse=True)
def holders(sec: FakeSec) -> None:
    serve(sec, HOLDER_FILINGS)


async def read(call_tool: CallTool, **arguments: object) -> GetBeneficialOwnersResult:
    result = await call_tool("get_beneficial_owners", {"company": "AAPL", **arguments})
    return GetBeneficialOwnersResult.model_validate(result)


async def test_lists_each_holders_latest_stake_largest_first(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2025-01-01")

    assert [
        (owner.holder, owner.holder_cik, owner.form, owner.percent_of_class)
        for owner in result.holders
    ] == [
        ("Example Founder", 9100008, "SCHEDULE 13D", 12.5),
        ("Example Capital Management", 9100001, "SCHEDULE 13G", 7.48),
        ("Example Activist LP", 9100003, "SCHEDULE 13D", 5.2),
        ("Example Group", 9100002, "SCHEDULE 13G/A", 0),
    ]
    capital = result.holders[1]
    assert capital.title == (
        "Example Capital Management in Apple Inc., SCHEDULE 13G filed 2026-04-29"
    )
    assert (capital.shares, str(capital.event_date), capital.structured) == (
        1099168953,
        "2026-03-31",
        True,
    )
    assert capital.url == (
        f"{APPLE_ARCHIVE}/000910000126000010/xslSCHEDULE_13G_X02/primary_doc.xml"
    )
    assert "gone below the threshold" in str(result.notes)


async def test_reads_filings_under_the_companys_own_account_and_keeps_those_about_it(
    call_tool: CallTool,
) -> None:
    result = await read(call_tool, since="2025-01-01")

    assert result.filings_read == 7
    assert "Example Founder" in [owner.holder for owner in result.holders]
    assert "2 filings report Apple Inc. as the holder of another company's stock" in str(
        result.notes
    )


async def test_reads_other_filers_first_and_counts_own_filings_left_unread(
    call_tool: CallTool, sec: FakeSec
) -> None:
    others = [
        holder_13g(number, f"2026-05-{number:02}", name=f"Example Fund {number}")
        for number in range(1, 26)
    ]
    serve(sec, [*others, *HOLDER_FILINGS])

    result = await read(call_tool)

    assert result.filings_read == 25
    assert not any(url.startswith(f"{APPLE_ARCHIVE}/0000320193") for url in sec.urls())
    assert "2 filings under Apple Inc.'s own account were not read" in str(result.notes)
    assert "Filings back to 2026-05-01 were read" in str(result.notes)


async def test_lists_a_free_text_filing_by_its_filer_without_a_stake(
    call_tool: CallTool,
) -> None:
    result = await read(call_tool, since="2024-01-01")

    free_text = result.holders[-1]
    assert (free_text.holder, free_text.holder_cik, free_text.structured) == (
        "EXAMPLE HOLDINGS INC",
        9100004,
        False,
    )
    assert (free_text.percent_of_class, free_text.stake_basis) == (None, None)
    assert "may report a stake under 5% or an exit" in str(result.notes)


async def test_reads_the_newest_filings_whatever_their_age_unless_given_a_date(
    call_tool: CallTool,
) -> None:
    every = await read(call_tool)
    recent = await read(call_tool, since="2025-01-01")

    assert "EXAMPLE HOLDINGS INC" in [owner.holder for owner in every.holders]
    assert not any("are not listed: leave out `since`" in note for note in every.notes)
    assert "EXAMPLE HOLDINGS INC" not in [owner.holder for owner in recent.holders]
    assert "Holders whose latest filing is before 2025-01-01 are not listed" in str(recent.notes)


async def test_keeps_the_persons_of_a_joint_filing_and_flags_when_their_amounts_differ(
    call_tool: CallTool,
) -> None:
    result = await read(call_tool, since="2026-02-01")

    activist = next(owner for owner in result.holders if owner.holder == "Example Activist LP")
    assert (activist.stake_basis, activist.percent_of_class, activist.shares) == (
        "largest_person",
        5.2,
        80000000,
    )
    assert [
        (person.name, person.cik, person.shares, person.percent_of_class)
        for person in activist.reporting_persons
    ] == [
        ("Example Activist LP", 9100003, 80000000, 5.2),
        ("Example Activist GP LLC", 9100007, 1000, 0.1),
    ]
    assert "1 joint filings give no total as a number" in str(result.notes)
    single = next(owner for owner in result.holders if owner.holder == "Example Group")
    assert (single.stake_basis, single.reporting_persons) == ("one_person", [])


async def test_gives_a_joint_filing_its_own_total_or_the_one_position_its_persons_share(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(
        sec,
        [
            holder_13g(
                1,
                "2026-06-02",
                persons=[("Example Fund A", "300", "3"), ("Example Fund B", "500", "5")],
                total=("800", "8"),
            ),
            holder_13g(
                2,
                "2026-06-01",
                persons=[("Example Parent", "600", "6"), ("Example Subsidiary", "600", "6")],
            ),
        ],
    )

    result = await read(call_tool)

    assert [
        (owner.holder, owner.stake_basis, owner.percent_of_class, owner.shares)
        for owner in result.holders
    ] == [
        ("Example Fund B", "filing_total", 8, 800),
        ("Example Parent", "same_for_all", 6, 600),
    ]
    assert not any("joint filings give no total" in note for note in result.notes)


async def test_never_takes_persons_without_amounts_for_one_shared_position(
    call_tool: CallTool, sec: FakeSec
) -> None:
    unreadable = "See Item 4"
    serve(
        sec,
        [
            holder_13g(
                1,
                "2026-06-01",
                persons=[
                    ("Example Parent", unreadable, unreadable),
                    ("Example Subsidiary", unreadable, unreadable),
                ],
                total=("600", "6"),
            )
        ],
    )

    result = await read(call_tool)

    assert [
        (owner.stake_basis, owner.percent_of_class, owner.shares) for owner in result.holders
    ] == [("filing_total", 6, 600)]


async def test_takes_item_4_s_total_when_the_one_person_gives_no_amounts(
    call_tool: CallTool, sec: FakeSec
) -> None:
    unreadable = "See Item 4"
    serve(
        sec,
        [
            holder_13g(
                1,
                "2026-06-01",
                persons=[("Example Fund", unreadable, unreadable)],
                total=("600", "6"),
            )
        ],
    )

    result = await read(call_tool)

    assert [
        (owner.stake_basis, owner.percent_of_class, owner.shares) for owner in result.holders
    ] == [("filing_total", 6, 600)]


def unnamed_holder(accession: str, filed: str) -> Filing:
    """A free-text Schedule 13G/A whose index page names no filer but the company."""
    return (
        accession,
        filed,
        "SC 13G/A",
        "d1.htm",
        f"{accession}-index.htm",
        free_text_index(form="SC 13G/A", filed=filed, holder="Apple Inc.", cik="0000320193"),
    )


async def test_keeps_filings_that_name_no_holder_apart(call_tool: CallTool, sec: FakeSec) -> None:
    newer, older = "0001193125-24-000002", "0001193125-24-000001"
    serve(sec, [unnamed_holder(newer, "2024-03-01"), unnamed_holder(older, "2024-02-01")])

    result = await read(call_tool, since="2024-01-01")

    assert [(owner.holder, owner.accession) for owner in result.holders] == [
        ("Unknown", newer),
        ("Unknown", older),
    ]


async def test_keeps_a_holders_latest_filing_per_class_and_says_the_classes_differ(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(
        sec,
        [
            holder_13g(1, "2026-06-03", security="Class A Common Stock"),
            holder_13g(1, "2026-06-02", security="Class B Common Stock"),
            holder_13g(1, "2026-06-01", security="Class A Common Stock, $1 par value"),
        ],
    )

    result = await read(call_tool)

    assert [(owner.filed.isoformat(), owner.security) for owner in result.holders] == [
        ("2026-06-03", "Class A Common Stock"),
        ("2026-06-02", "Class B Common Stock"),
    ]
    assert "percents are of different classes" in str(result.notes)


async def test_keeps_classes_named_after_the_class_title_apart(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(
        sec,
        [
            holder_13g(1, "2026-06-03", security="Common Stock (Class A)"),
            holder_13g(1, "2026-06-02", security="Common Stock, Class B, $0.01 par value"),
        ],
    )

    result = await read(call_tool)

    assert [owner.filed.isoformat() for owner in result.holders] == ["2026-06-03", "2026-06-02"]
    assert sorted(owner.title for owner in result.holders) == [
        "Example Fund in Apple Inc. Common Stock Class A, SCHEDULE 13G filed 2026-06-03",
        "Example Fund in Apple Inc. Common Stock Class B, SCHEDULE 13G filed 2026-06-02",
    ]


async def test_takes_a_class_named_before_or_after_the_title_as_one_class(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(
        sec,
        [
            holder_13g(1, "2026-06-03", security="Common Stock (Class A)"),
            holder_13g(1, "2026-06-02", security="Class B Common Stock"),
            holder_13g(1, "2026-06-01", security="Class A Common Stock"),
        ],
    )

    result = await read(call_tool)

    assert [(owner.filed.isoformat(), owner.security) for owner in result.holders] == [
        ("2026-06-03", "Common Stock (Class A)"),
        ("2026-06-02", "Class B Common Stock"),
    ]


async def test_names_the_class_in_the_titles_of_a_holder_listed_for_several(
    call_tool: CallTool, sec: FakeSec
) -> None:
    class_a = holder_13g(1, "2026-06-02", security="Class A Common Stock, $0.01 par value")
    class_b = holder_13g(1, "2026-06-02", security="Class B Common Stock")
    other = holder_13g(2, "2026-06-02", name="Other Fund", security="Class B Common Stock")
    serve(sec, [class_a, (f"{class_b[0][:-1]}9", *class_b[1:]), other])

    result = await read(call_tool)

    assert sorted(owner.title for owner in result.holders) == [
        "Example Fund in Apple Inc. Class A Common Stock, SCHEDULE 13G filed 2026-06-02",
        "Example Fund in Apple Inc. Class B Common Stock, SCHEDULE 13G filed 2026-06-02",
        "Other Fund in Apple Inc., SCHEDULE 13G filed 2026-06-02",
    ]


async def test_says_when_a_holder_is_listed_under_two_ciks(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(
        sec,
        [
            holder_13g(1, "2026-06-01", name="Example Asset Management, Inc."),
            (
                "0001193125-24-000001",
                "2024-02-01",
                "SC 13G/A",
                "d1.htm",
                "0001193125-24-000001-index.htm",
                free_text_index(
                    form="SC 13G/A",
                    filed="2024-02-01",
                    holder="Example Asset Management Inc",
                    cik="0009300001",
                ),
            ),
        ],
    )

    result = await read(call_tool)

    assert len(result.holders) == 2
    assert "Example Asset Management, Inc.: listed under more than one CIK" in str(result.notes)


@pytest.mark.parametrize(
    "body",
    [
        b"<html>Try again later</html>",
        b'<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g"><headerData>',
    ],
    ids=["not_a_schedule", "cut_short"],
)
async def test_counts_a_body_that_does_not_parse_as_unread_without_keeping_it(
    call_tool: CallTool, sec: FakeSec, body: bytes
) -> None:
    filing = holder_13g(1, "2026-06-01")
    serve(sec, [filing])
    url = f"{APPLE_ARCHIVE}/{filing[0].replace('-', '')}/primary_doc.xml"
    sec.pages[url] = body

    busy = await read(call_tool)
    sec.pages[url] = filing[5]
    fixed = await read(call_tool)

    assert (busy.holders, busy.reason) == ([], "no_matching_filings")
    assert "1 of the filings read could not be read on sec.gov" in str(busy.notes)
    assert [owner.holder for owner in fixed.holders] == ["Example Fund"]


async def test_says_a_listed_stake_may_have_a_newer_filing_that_could_not_be_read(
    call_tool: CallTool, sec: FakeSec
) -> None:
    newer = holder_13g(1, "2026-06-02")
    older = holder_13g(1, "2026-06-01", persons=[("Example Fund", "900", "9")])
    serve(sec, [newer, older])
    del sec.pages[f"{APPLE_ARCHIVE}/{newer[0].replace('-', '')}/primary_doc.xml"]

    result = await read(call_tool)

    assert [owner.percent_of_class for owner in result.holders] == [9]
    assert "a listed stake may have a newer filing among them" in str(result.notes)


async def test_answers_with_a_reason_when_no_filing_read_is_about_the_company(
    call_tool: CallTool, sec: FakeSec
) -> None:
    serve(sec, [filing for filing in HOLDER_FILINGS if filing[0].startswith("0009100005")])

    result = await read(call_tool)

    assert (result.holders, result.filings_read) == ([], 1)
    assert result.reason == "no_matching_filings"


async def test_answers_a_company_without_holders_with_a_reason(call_tool: CallTool) -> None:
    result = await read(call_tool, since="2026-05-01")

    assert result.holders == []
    assert result.reason == "no_matching_filings"


async def test_points_an_unknown_company_to_find_company(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="find_company"):
        await call_tool("get_beneficial_owners", {"company": "XYZQ"})
