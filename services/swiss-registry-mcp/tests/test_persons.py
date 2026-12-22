import asyncio
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from datetime import date
import importlib
import json
import logging
import time
from types import SimpleNamespace
from typing import cast, Literal
from unittest.mock import AsyncMock

from fastmcp import Client
from fastmcp.client.client import CallToolResult
import httpx2
from mcp.types import TextContent
from mcp_openapi.retry import RetryAfterPolicy
import pytest
import tenacity

from swiss_registry_mcp import contexts
from swiss_registry_mcp.contexts.companies import find_firm
from swiss_registry_mcp.contexts.persons import ArchiveCompany
from swiss_registry_mcp.contexts.persons import LiveCompany
from swiss_registry_mcp.contexts.persons import parse_person_entries
from swiss_registry_mcp.contexts.persons import PersonEntry
from swiss_registry_mcp.contexts.persons import PersonEvent
from swiss_registry_mcp.contexts.persons.find_persons import _summary
from swiss_registry_mcp.contexts.persons.get_board_history import AFTER_WINDOW_NOTE
from swiss_registry_mcp.contexts.persons.get_board_history import LATER_CUT_NOTE
from swiss_registry_mcp.contexts.persons.get_board_history import SEATS_CUT_SHORT_NOTE
from swiss_registry_mcp.contexts.persons.get_person_mandates import _choose
from swiss_registry_mcp.contexts.persons.get_person_mandates import _firm_notes
from swiss_registry_mcp.contexts.persons.get_person_mandates import _firms
from swiss_registry_mcp.contexts.persons.get_person_mandates import _mandate
from swiss_registry_mcp.contexts.persons.get_person_mandates import _mandates
from swiss_registry_mcp.contexts.persons.get_person_mandates import PersonNotFoundError
from swiss_registry_mcp.contexts.persons.identity import candidates
from swiss_registry_mcp.contexts.persons.identity import people
from swiss_registry_mcp.contexts.persons.identity import within_lookback
from swiss_registry_mcp.contexts.persons.notices import Budget
from swiss_registry_mcp.contexts.persons.notices import ReadNotice
from swiss_registry_mcp.contexts.persons.passages import unparsed_passages
from swiss_registry_mcp.contexts.persons.periods import build_periods
from swiss_registry_mcp.contexts.persons.periods import lookback_cutoff
from swiss_registry_mcp.contexts.persons.periods import lookback_note
from swiss_registry_mcp.shared import RETRY_GATE
from swiss_registry_mcp.upstream import Firm
from swiss_registry_mcp.upstream import FirmRef
from swiss_registry_mcp.upstream import NoticeLanguage
from swiss_registry_mcp.upstream import SearchQuery
from swiss_registry_mcp.upstream import Upstream
from swiss_registry_mcp.upstream import UpstreamError
from swiss_registry_mcp.upstream.http import fetch
from swiss_registry_mcp.upstream.zefix_models import SearchPage
from tests.offline_server import BRANCH_UIDS
from tests.offline_server import build_server
from tests.offline_server import fake_zefix
from tests.offline_server import HEAD
from tests.offline_server import HEAD_UID
from tests.offline_server import OTHER_SEAT
from tests.offline_server import pdf_of
from tests.offline_server import row
from tests.offline_server import uid_of

PERSON_MANDATES = importlib.import_module("swiss_registry_mcp.contexts.persons.get_person_mandates")
BOARD_HISTORY = importlib.import_module("swiss_registry_mcp.contexts.persons.get_board_history")
CLIENT_UID, GONE_UID, OTHER_UID = (
    next(uid for uid in map(uid_of, range(start, start + 20)) if uid) for start in (200, 300, 400)
)
HEAD_CHID = "CH-020.3.000.000-0"
OTHER_CHID = "CH-036.3.000.001-2"
FIRMS = [
    row(201, CLIENT_UID, "Example Client AG", legalSeat="Basel"),
    row(202, GONE_UID, "Example Gone AG", status="GELOESCHT", deleteDate="2017-06-30"),
    row(203, OTHER_UID, "Example Bern AG", chid="CH03630000012", chidFormatted="CH-036-3000001-2"),
]
HANS = "Muster, Hans, von Musterdorf"
BOARD = "Mitglied des Verwaltungsrates, mit Kollektivunterschrift zu zweien"
ENTERED = "Eingetragene Personen neu oder mutierend:"
LEFT = "Ausgeschiedene Personen und erloschene Unterschriften:"
HANS_ARGS: dict[str, object] = {
    "last_name": "Muster",
    "first_name": "Hans",
    "origin": "Musterdorf",
    "residence": "Zuerich",
}


def archived(
    number: int, published: str, *lines: str, title: str, closing: str
) -> tuple[dict[str, str], bytes]:
    """An archive notice's row, and its PDF, whose last line pairs its id with a company's."""
    row = {
        "id": str(number),
        "heading": "hr",
        "title": title,
        "publicationTime": f"{published}T00:00:00.000Z",
    }
    return row, pdf_of(*lines, closing.format(number=f"{number:08d}"))


OLD_CLOSING = "Tagebuch Nr. 1 ({number} / %s)"
NEW_CLOSING = "Tagesregister-Nr. 1 / %s / {number}"
ARCHIVE = {
    "1000001": archived(
        1000001,
        "2005-03-01",
        f"Example Holding AG, in Zuerich, Aktiengesellschaft. {ENTERED} {HANS}, in Zuerich,",
        "Mitglied des Verwaltungs-",
        "rates, mit Kollektivunterschrift zu zweien; Beispiel, Anna, von Beispielhausen, in",
        "Basel, Praesidentin des Verwaltungsrates, mit Kollektivunterschrift zu zweien.",
        title="Example Holding AG, Zuerich",
        closing=OLD_CLOSING % HEAD_CHID,
    ),
    "1000002": archived(
        1000002,
        "2010-06-01",
        f"Example Holding AG, in Zuerich. {ENTERED} Beispiel-Muster, Anna, von Beispielhausen,",
        "in Basel, Praesidentin des Verwaltungsrates, mit Kollektivunterschrift zu zweien",
        "[bisher: Beispiel, Anna].",
        title="Example Holding AG, Zuerich",
        closing=NEW_CLOSING % HEAD_CHID,
    ),
    "1000003": archived(
        1000003,
        "2016-04-01",
        f"Example AG, in Zuerich, {HEAD_UID}. {LEFT} {HANS}, in Zuerich, {BOARD}.",
        title="Example AG, Zuerich",
        closing=NEW_CLOSING % HEAD_UID,
    ),
    "1000004": archived(
        1000004,
        "2018-03-01",
        f"Example AG, in Zuerich, {HEAD_UID}. {ENTERED} {HANS}, in Zuerich, Praesident des",
        "Verwaltungsrates, mit Einzelunterschrift.",
        title="Example AG, Zuerich",
        closing=NEW_CLOSING % HEAD_UID,
    ),
    "1000005": archived(
        1000005,
        "2012-05-01",
        f"Example Gone AG, in Bern. {ENTERED} {HANS}, in Zuerich, {BOARD}.",
        title="Example Gone AG, Bern",
        closing=NEW_CLOSING % GONE_UID,
    ),
    # Example Gone AG lists Hans in Zuerich the same year, and Bern comes back years later:
    # this Hans is someone else.
    "1000006": archived(
        1000006,
        "2012-08-01",
        f"Example Bern AG, in Bern. {ENTERED} {HANS}, in Bern,",
        "Geschaeftsfuehrer, mit Einzelunterschrift.",
        title="Example Bern AG, Bern",
        closing=OLD_CLOSING % OTHER_CHID,
    ),
    "1000007": archived(
        1000007,
        "2017-06-01",
        f"Example Bern AG, in Bern. {ENTERED} {HANS}, in Bern,",
        "Geschaeftsfuehrer, mit Einzelunterschrift.",
        title="Example Bern AG, Bern",
        closing=NEW_CLOSING % OTHER_CHID,
    ),
    # A client of Example AG: a search by Example AG's UID finds it, but it closes with its own.
    "1000008": archived(
        1000008,
        "2015-01-01",
        f"Example Client AG, in Basel. Revisionsstelle: Example AG ({HEAD_UID}). {ENTERED} Klein,",
        f"Max, von Kleinstadt, in Basel, {BOARD}.",
        title="Example Client AG, Basel",
        closing=NEW_CLOSING % CLIENT_UID,
    ),
}
ARCHIVE_SEARCHES = {
    f'"{HANS.split(", von", maxsplit=1)[0]}"': [
        "1000001",
        "1000003",
        "1000004",
        "1000005",
        "1000006",
        "1000007",
    ],
    HEAD_UID: ["1000008", "1000004", "1000003"],
    HEAD_CHID: ["1000002", "1000001"],
}
# Every archived Hans notice writes his origin.
ARCHIVE_SEARCHES['"Muster, Hans" "Musterdorf"'] = ARCHIVE_SEARCHES['"Muster, Hans"']


def live(
    number: int, published: str, *, uid: str, name: str, text: str, language: str = "de"
) -> tuple[str, dict[str, object], bytes]:
    """A live notice's id, row and XML, whose structured company is `uid`."""
    notice_id = f"00000000-0000-4000-8000-{number:012d}"
    xml = f"""<?xml version='1.0' encoding='UTF-8'?>
<HR02:publication xmlns:HR02="https://shab.ch/shab/HR02-export">
<meta><id>{notice_id}</id><language>{language}</language></meta>
<content><publicationText>{text}</publicationText>
<commonsNew><company><name>{name}</name><uid>{uid}</uid></company></commonsNew></content>
</HR02:publication>"""
    meta = {
        "id": notice_id,
        "publicationNumber": f"HR02-{number}",
        "publicationDate": f"{published}T00:00:00.000Z",
        "subRubric": "HR02",
        "title": {"de": f"Mutation {name}"},
    }
    return notice_id, {"meta": meta, "content": None}, xml.encode()


LIVE = [
    live(
        1,
        "2020-05-04",
        uid=HEAD_UID,
        name="Example AG",
        text=f"Example AG, in Zuerich, {HEAD_UID}. {ENTERED} {HANS}, in Zuerich, Praesident "
        "des Verwaltungsrates, mit Kollektivunterschrift zu zweien [bisher: mit "
        "Einzelunterschrift].",
    ),
    # Its text names the auditor's UID first; its structured company is the client. It writes
    # a title, so only the search for "Muster, Dr. Hans" finds it.
    live(
        2,
        "2021-09-01",
        uid=CLIENT_UID,
        name="Example Client AG",
        text=f"Revisionsstelle: Example AG ({HEAD_UID}). Example Client AG, in Basel, "
        f"{CLIENT_UID}. {ENTERED} Muster, Dr. Hans, von Musterdorf, in Zuerich, Mitglied des "
        "Verwaltungsrates, mit Einzelunterschrift.",
    ),
    # It names Hans in a sentence the parser does not read.
    live(
        3,
        "2022-01-10",
        uid=CLIENT_UID,
        name="Example Client AG",
        text=f"Example Client AG, in Basel, {CLIENT_UID}. Die Unterschrift von Muster, Hans ist "
        "erloschen.",
    ),
]
# Two people named Eva Beispiel join one board; one of them takes the name Neu.
RENAMES = [
    live(
        10,
        "2019-03-01",
        uid=HEAD_UID,
        name="Example AG",
        text=f"Example AG, in Zuerich, {HEAD_UID}. {ENTERED} Beispiel, Eva, von Adorf, in Basel, "
        f"{BOARD}; Beispiel, Eva, von Bdorf, in Basel, {BOARD}.",
    ),
    live(
        11,
        "2021-03-01",
        uid=HEAD_UID,
        name="Example AG",
        text=f"Example AG, in Zuerich, {HEAD_UID}. {ENTERED} Neu, Eva, von Bdorf, in Basel, "
        f"{BOARD} [bisher: Beispiel, Dr. Eva].",
    ),
]
LIVE_SEARCHES = {
    '"Muster, Hans"': [LIVE[0], LIVE[2]],
    '"Muster, Dr. Hans"': [LIVE[1]],
    # The third live notice names Hans without his origin.
    '"Muster, Hans" "Musterdorf"': [LIVE[0]],
    '"Muster, Dr. Hans" "Musterdorf"': [LIVE[1]],
    HEAD_UID: LIVE[:2],
}
LIVE_XML = {f"/publications/{key}/xml": xml for key, _, xml in [*LIVE, *RENAMES]}


def fake(request: httpx2.Request) -> httpx2.Response:
    """Zefix, the live SHAB API and its archive, holding the notices above."""
    path, params = request.url.path.removeprefix("/api/v1"), request.url.params
    if request.url.host == "shab-archive.example.com":
        if path == "/archive/public":
            end = next(iter(params.get_list("publicationDate.end")), "9999")
            rows = [
                ARCHIVE[key][0]
                for key in ARCHIVE_SEARCHES.get(params["keyword"], [])
                if ARCHIVE[key][0]["publicationTime"][:10] <= end
            ]
            return httpx2.Response(200, json={"content": rows, "total": len(rows)})
        notice = ARCHIVE.get(path.removeprefix("/archive/").removesuffix("/pdf"))
        return httpx2.Response(200, content=notice[1]) if notice else httpx2.Response(404)
    if request.url.host == "shab.example.com":
        if path == "/publications":
            searched = params["keyword"] if "keyword" in params else params["uids"]
            start = next(iter(params.get_list("publicationDate.start")), "0")
            end = next(iter(params.get_list("publicationDate.end")), "9999")
            rows = [
                row
                for _, row, _ in LIVE_SEARCHES.get(searched, [])
                if start <= cast(dict[str, str], row["meta"])["publicationDate"][:10] <= end
            ]
            return httpx2.Response(200, json={"content": rows, "total": len(rows)})
        xml = LIVE_XML.get(path)
        return httpx2.Response(200, content=xml) if xml else httpx2.Response(404)
    if path == "/firm/search.json":
        body = cast(dict[str, str], json.loads(request.content))
        wanted = body["name"].replace("-", "").replace(".", "")
        found = [firm for firm in FIRMS if wanted in (firm["uid"], firm["chid"])]
        if found:
            return httpx2.Response(200, json={"list": found, "hasMoreResults": False})
    return fake_zefix(request)


async def call(
    name: str,
    arguments: dict[str, object],
    *,
    handler: Callable[[httpx2.Request], httpx2.Response]
    | Callable[[httpx2.Request], Coroutine[None, None, httpx2.Response]] = fake,
    lookback_years: int = 10,
) -> CallToolResult:
    server = build_server(
        upstream_transport=httpx2.MockTransport(handler), lookback_years=lookback_years
    )
    async with Client(server) as client:
        return await client.call_tool(name, arguments, raise_on_error=False)


async def mandates_of_hans() -> contexts.PersonMandates:
    result = await call(
        "get_person_mandates",
        HANS_ARGS,
    )
    return contexts.PersonMandates.model_validate(result.structured_content)


def periods_at(mandates: contexts.PersonMandates, name: str) -> list[tuple[object, ...]]:
    mandate = next(m for m in mandates.mandates if m.company.name == name)
    return [
        (p.from_date and p.from_date.isoformat(), p.to_date and p.to_date.isoformat(), p.ended_by)
        for p in mandate.periods
    ]


async def test_find_persons_splits_a_name_at_two_residences_and_says_so() -> None:
    result = await call("find_persons", {"last_name": "Muster", "first_name": "Hans"})

    found = contexts.PersonCandidates.model_validate(result.structured_content)
    summary = [
        (c.origin, [r.place for r in c.residences], c.first_year, c.last_year, c.notices)
        for c in found.candidates
    ]
    assert summary == [
        ("Musterdorf", ["Zuerich"], 2005, 2021, 6),
        ("Musterdorf", ["Bern"], 2012, 2017, 2),
    ]
    assert [(c.name, c.on_board) for c in found.candidates[0].companies] == [
        ("Example Holding AG", True),
        ("Example Gone AG", True),
        ("Example AG", True),
        ("Example Client AG", True),
    ]
    assert [c.possible_split for c in found.candidates] == [
        ["Hans, of Musterdorf, in Bern 2012-2017"],
        ["Hans, of Musterdorf, in Zuerich 2005-2021"],
    ]


async def test_mandates_ask_for_a_residence_when_two_people_share_an_origin() -> None:
    result = await call(
        "get_person_mandates", {"last_name": "Muster", "first_name": "Hans", "origin": "Musterdorf"}
    )

    assert result.is_error
    assert (
        "1. Hans, of Musterdorf, in Zuerich 2005-2021, 6 notices: pass residence Zuerich. "
        "2. Hans, of Musterdorf, in Bern 2012-2017, 2 notices: pass residence Bern."
    ) in cast(TextContent, result.content[0]).text


async def test_mandates_keep_a_company_left_and_rejoined_as_one_with_two_periods() -> None:
    mandates = await mandates_of_hans()

    assert periods_at(mandates, "Example AG") == [
        ("2005-03-01", "2016-04-01", "exit_notice"),
        ("2018-03-01", None, None),
    ]
    head = next(m for m in mandates.mandates if m.company.name == "Example AG")
    assert head.company.uid == HEAD_UID
    assert head.periods[1].roles == [
        "Praesident des Verwaltungsrates, mit Einzelunterschrift",
        "Praesident des Verwaltungsrates, mit Kollektivunterschrift zu zweien",
    ]


async def test_mandates_take_a_live_company_from_its_structured_uid_not_its_text() -> None:
    mandates = await mandates_of_hans()

    assert periods_at(mandates, "Example Client AG") == [("2021-09-01", None, None)]
    head = next(m for m in mandates.mandates if m.company.name == "Example AG")
    assert all("mit Einzelunterschrift" not in role for role in head.periods[0].roles)


async def test_mandates_include_a_notice_that_writes_a_title_before_the_name() -> None:
    mandates = await mandates_of_hans()

    client = next(m for m in mandates.mandates if m.company.name == "Example Client AG")
    assert client.name_variants == ["Hans"]


@pytest.mark.parametrize(("failures", "missing"), [(1, []), (2, [1])], ids=["once", "twice"])
async def test_a_notice_both_searches_list_counts_once_whatever_its_first_fetch(
    failures: int, missing: list[int]
) -> None:
    fetches = 0

    def failing(request: httpx2.Request) -> httpx2.Response:
        nonlocal fetches
        if request.url.path.endswith(f"/publications/{LIVE[0][0]}/xml"):
            fetches += 1
            if fetches <= failures:
                return httpx2.Response(404)
        return fake(request)

    result = await call(
        "get_person_mandates",
        HANS_ARGS,
        handler=failing,
    )

    mandates = contexts.PersonMandates.model_validate(result.structured_content)
    assert [
        int(note.rsplit(" ", 1)[1].rstrip("."))
        for note in mandates.notes
        if note.startswith("Notices that could not be fetched")
    ] == missing
    assert (
        "Notices naming the origin Musterdorf were searched and read first; 1 that the name "
        "search alone found were read after them." in mandates.notes
    )


@pytest.mark.parametrize(
    ("max_requests", "expected"),
    [
        (
            250,
            [
                "Notices naming the origin Musterdorf were searched and read first; 1 that the "
                "name search alone found were read after them.",
                "Notices skipped for naming no company to tie them to: 1.",
            ],
        ),
        (
            26,
            [
                "Notices naming the origin Musterdorf were searched and read first; 0 that the "
                "name search alone found were read after them, and the cap of 26 requests and 45 "
                "seconds per call left up to 1 of those unread: they matter only where a notice "
                "leaves out the origin or writes it differently.",
                "Notices that could not be fetched, so are missing: 1.",
            ],
        ),
    ],
    ids=["no_company", "no_retry"],
)
async def test_a_notice_whose_first_fetch_failed_ends_with_one_coverage_status(
    max_requests: int, expected: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("swiss_registry_mcp.contexts.persons.notices.MAX_REQUESTS", max_requests)
    fetches = 0
    no_company = LIVE[0][2].replace(f"<uid>{HEAD_UID}</uid>".encode(), b"")

    def failing_then_no_company(request: httpx2.Request) -> httpx2.Response:
        nonlocal fetches
        if request.url.path.endswith(f"/publications/{LIVE[0][0]}/xml"):
            fetches += 1
            return (
                httpx2.Response(404) if fetches == 1 else httpx2.Response(200, content=no_company)
            )
        return fake(request)

    result = await call("get_person_mandates", HANS_ARGS, handler=failing_then_no_company)

    notes = contexts.PersonMandates.model_validate(result.structured_content).notes
    assert [note for note in notes if note.startswith(("Notices ", "The cap"))] == expected


async def test_a_branch_s_notice_counts_toward_its_head_office(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notice_id, meta, xml = live(
        4,
        "2019-02-01",
        uid=BRANCH_UIDS[0],
        name="Example AG",
        text=f"Example AG, Zweigniederlassung in Town 0, {BRANCH_UIDS[0]}. {ENTERED} {HANS}, in "
        f"Zuerich, {BOARD}.",
    )
    monkeypatch.setitem(
        LIVE_SEARCHES, '"Muster, Hans" "Musterdorf"', [LIVE[0], (notice_id, meta, xml)]
    )
    monkeypatch.setitem(LIVE_XML, f"/publications/{notice_id}/xml", xml)

    mandates = await mandates_of_hans()

    assert [m.company.uid for m in mandates.mandates].count(HEAD_UID) == 1
    assert BRANCH_UIDS[0] not in [m.company.uid for m in mandates.mandates]
    assert periods_at(mandates, "Example AG")[-1] == ("2018-03-01", None, None)


async def test_mandates_do_not_show_a_person_with_no_role_in_the_lookback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for keyword in ('"Beispiel, Anna"', '"Beispiel, Anna" "Beispielhausen"'):
        monkeypatch.setitem(ARCHIVE_SEARCHES, keyword, ["1000002", "1000001"])

    result = await call(
        "get_person_mandates",
        {"last_name": "Beispiel", "first_name": "Anna", "origin": "Beispielhausen"},
    )

    assert result.is_error
    assert (
        "People of this name with no role active in the last 10 years: 1, not shown."
        in cast(TextContent, result.content[0]).text
    )


async def test_mandates_end_with_the_company_s_deletion() -> None:
    mandates = await mandates_of_hans()

    assert periods_at(mandates, "Example Gone AG") == [
        ("2012-05-01", "2017-06-30", "company_deletion")
    ]
    assert any("not proven current" in note for note in mandates.notes)


async def test_board_history_reads_the_company_s_own_notices_by_uid_and_ch_id() -> None:
    result = await call("get_board_history", {"uid": HEAD_UID})

    history = contexts.BoardHistory.model_validate(result.structured_content)
    assert [
        (h.last_name, [(p.from_date and p.from_date.isoformat(), p.ended_by) for p in h.periods])
        for h in history.holders
    ] == [
        ("Muster", [("2005-03-01", "exit_notice"), ("2018-03-01", None)]),
        ("Beispiel-Muster", [("2010-06-01", None)]),
    ]
    assert history.notices_read == 7
    assert (
        "Holders with no role active in the last 10 years: 1, not shown. PERSON_LOOKBACK_YEARS "
        "sets the cut." in history.notes
    )


@pytest.mark.parametrize("formatted_only", [False, True], ids=["row_chid", "formatted_only"])
async def test_board_history_reads_the_ch_id_of_the_search_row_when_the_detail_omits_it(
    formatted_only: bool,
) -> None:
    def no_detail_chid(request: httpx2.Request) -> httpx2.Response:
        response = fake(request)
        if request.url.path.endswith("/withoutShabPub.json"):
            detail = {**json.loads(response.content), "chid": None, "chidFormatted": None}
            return httpx2.Response(200, json=detail)
        if formatted_only and request.url.path.endswith("/firm/search.json"):
            page = cast(dict[str, list[dict[str, object]]], json.loads(response.content))
            rows = [{**row, "chid": None} for row in page["list"]]
            return httpx2.Response(200, json={**page, "list": rows})
        return response

    result = await call("get_board_history", {"uid": HEAD_UID}, handler=no_detail_chid)

    history = contexts.BoardHistory.model_validate(result.structured_content)
    assert [h.last_name for h in history.holders] == ["Muster", "Beispiel-Muster"]
    assert history.notices_read == 7


async def test_board_history_keeps_the_roles_that_overlap_the_window() -> None:
    result = await call("get_board_history", {"uid": HEAD_UID, "date_from": "2017-01-01"})

    history = contexts.BoardHistory.model_validate(result.structured_content)
    assert [(h.last_name, len(h.periods)) for h in history.holders] == [
        ("Beispiel-Muster", 1),
        ("Muster", 1),
    ]


async def test_board_history_says_when_it_did_not_read_past_the_window() -> None:
    open_window = await call("get_board_history", {"uid": HEAD_UID})
    closed_window = await call("get_board_history", {"uid": HEAD_UID, "date_to": "2019-01-01"})

    notes = [
        contexts.BoardHistory.model_validate(result.structured_content).notes
        for result in (open_window, closed_window)
    ]
    assert [AFTER_WINDOW_NOTE in found for found in notes] == [False, True]


@pytest.mark.parametrize(
    "seat",
    [
        FirmRef(name="Example AG", ehraid=99, chid="CH09930000001"),
        FirmRef(name="Example AG", ehraid=99, chid_formatted="CH-099-3000000-1"),
    ],
    ids=["chid", "formatted_only"],
)
async def test_board_history_reads_the_notices_of_every_seat_of_the_uid(
    monkeypatch: pytest.MonkeyPatch, seat: FirmRef
) -> None:
    seat_chid = "CH-099.3.000.000-1"

    async def with_a_second_seat(
        *, upstream: Upstream, identifier: str, field: Literal["uid", "chid"]
    ) -> tuple[Firm, list[FirmRef], bool]:
        firm, seats, complete = await find_firm(
            upstream=upstream, identifier=identifier, field=field
        )
        return firm, [*seats, seat], complete

    monkeypatch.setattr(BOARD_HISTORY, "find_firm", with_a_second_seat)
    monkeypatch.setitem(
        ARCHIVE,
        "1000009",
        archived(
            1000009,
            "2018-01-01",
            f"Example AG, in Bern. {LEFT} Beispiel-Muster, Anna, von Beispielhausen, in Basel,",
            "Praesidentin des Verwaltungsrates, mit Kollektivunterschrift zu zweien.",
            title="Example AG, Bern",
            closing=NEW_CLOSING % seat_chid,
        ),
    )
    monkeypatch.setitem(ARCHIVE_SEARCHES, seat_chid, ["1000009"])

    result = await call("get_board_history", {"uid": HEAD_UID}, lookback_years=100)

    history = contexts.BoardHistory.model_validate(result.structured_content)
    anna = next(h for h in history.holders if h.last_name == "Beispiel-Muster")
    assert [(p.to_date and p.to_date.isoformat(), p.ended_by) for p in anna.periods] == [
        ("2018-01-01", "exit_notice")
    ]


async def test_board_history_lets_a_live_seat_or_the_latest_deletion_decide_the_uid_s_closure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def moved(
        other_seat: str, deleted: date | None
    ) -> Callable[..., Coroutine[None, None, object]]:
        async def with_the_head_deleted(
            *, upstream: Upstream, identifier: str, field: Literal["uid", "chid"]
        ) -> tuple[Firm, list[FirmRef], bool]:
            firm, seats, complete = await find_firm(
                upstream=upstream, identifier=identifier, field=field
            )
            old = firm.model_copy(update={"status": "GELOESCHT", "delete_date": date(2011, 1, 1)})
            moved = [
                seat.model_copy(update={"status": other_seat, "delete_date": deleted})
                for seat in seats
            ]
            return old, moved, complete

        return with_the_head_deleted

    shown: list[tuple[date | None, set[date | None], list[str]]] = []
    for other_seat, deleted in (("EXISTIEREND", None), ("GELOESCHT", date(2012, 1, 1))):
        monkeypatch.setattr(BOARD_HISTORY, "find_firm", moved(other_seat, deleted))
        result = await call("get_board_history", {"uid": HEAD_UID})
        history = contexts.BoardHistory.model_validate(result.structured_content)
        ends = {
            p.to_date
            for h in history.holders
            for p in h.periods
            if p.ended_by == "company_deletion"
        }
        shown.append((history.deleted_on, ends, [h.last_name for h in history.holders]))

    assert shown == [
        (None, set(), ["Muster", "Beispiel-Muster"]),
        (date(2012, 1, 1), {date(2012, 1, 1)}, ["Muster"]),
    ]


async def test_the_request_cap_cuts_the_reading_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("swiss_registry_mcp.contexts.persons.notices.MAX_REQUESTS", 6)

    result = await call("find_persons", {"last_name": "Muster", "first_name": "Hans"})

    found = contexts.PersonCandidates.model_validate(result.structured_content)
    assert found.notices_read == 2
    assert any(
        "cap of 6 requests and 45 seconds per call left up to 7 matching notices" in note
        for note in found.notes
    )


async def test_a_listing_the_cap_never_starts_is_named_in_the_notes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("swiss_registry_mcp.contexts.persons.notices.MAX_REQUESTS", 1)

    result = await call("find_persons", {"last_name": "Muster", "first_name": "Hans"})

    found = contexts.PersonCandidates.model_validate(result.structured_content)
    assert (
        "The archived notices from 2002 to August 2018 could not all be listed, so roles "
        "recorded only there may be missing." in found.notes
    )


async def test_the_cap_and_a_failing_zefix_lookup_are_each_named_in_the_notes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("swiss_registry_mcp.contexts.persons.notices.MAX_REQUESTS", 10)
    monkeypatch.setattr(PERSON_MANDATES, "_ZEFIX_SHARE", 0.1)

    def head_down(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/v1/firm/search.json" and HEAD_UID in request.content.decode():
            return httpx2.Response(500)
        return fake(request)

    result = await call(
        "get_person_mandates",
        HANS_ARGS,
        handler=head_down,
    )

    mandates = contexts.PersonMandates.model_validate(result.structured_content)
    assert [n for n in mandates.notes if "Zefix" in n] == [
        "The cap of 10 requests and 45 seconds per call left 2 companies unchecked in Zefix: no "
        "deletion ends their roles, and their notices by CH-ID and by UID may show as two "
        "companies.",
        "Companies whose Zefix lookup failed, so no deletion ends their roles: 1.",
    ]


async def test_a_retry_takes_a_request_from_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("swiss_registry_mcp.contexts.persons.notices.MAX_REQUESTS", 3)
    sent: list[httpx2.Request] = []

    def busy(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(503)

    policy = RetryAfterPolicy(max_attempts=10, backoff=tenacity.wait_none())
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(busy)) as http:
        with Budget() as budget, pytest.raises(UpstreamError, match="request cap stopped a retry"):
            budget.take(1)
            await fetch(http, policy, http.build_request("GET", "https://x.example"), deadline=5)

    assert (len(sent), budget.left) == (3, 0)


@pytest.mark.parametrize("old_name", ["Beispiel, Dr. Eva]", "Beispiel , Dr. Eva ]"])
async def test_board_history_ends_the_old_name_only_of_the_person_renamed(
    monkeypatch: pytest.MonkeyPatch, old_name: str
) -> None:
    monkeypatch.setitem(LIVE_SEARCHES, HEAD_UID, RENAMES)
    rename_xml = RENAMES[1][2].replace(b"Beispiel, Dr. Eva]", old_name.encode())
    monkeypatch.setitem(LIVE_XML, f"/publications/{RENAMES[1][0]}/xml", rename_xml)

    result = await call("get_board_history", {"uid": HEAD_UID}, lookback_years=100)

    history = contexts.BoardHistory.model_validate(result.structured_content)
    assert {
        (h.last_name, h.origin, tuple((str(p.from_date), str(p.to_date)) for p in h.periods))
        for h in history.holders
        if h.first_names == "Eva"
    } == {
        ("Beispiel", "Adorf", (("2019-03-01", "None"),)),
        ("Beispiel", "Bdorf", (("2019-03-01", "2021-03-01"),)),
        ("Neu", "Bdorf", (("2021-03-01", "None"),)),
    }


def answering(
    host: str, path_end: str, status: int, *, content: bytes = b""
) -> Callable[[httpx2.Request], httpx2.Response]:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.host == host and request.url.path.endswith(path_end):
            return httpx2.Response(status, content=content)
        return fake(request)

    return handler


NO_COMPANY_XML = LIVE[0][2].replace(f"<uid>{HEAD_UID}</uid>".encode(), b"")


@pytest.mark.parametrize(
    ("handler", "note", "years"),
    [
        (
            answering("shab-archive.example.com", "/archive/public", 500),
            "The archived notices from 2002 to August 2018 could not all be listed, so roles "
            "recorded only there may be missing.",
            [(2020, 2021)],
        ),
        (
            answering("shab.example.com", "/publications", 500),
            "The notices since September 2018 could not all be listed, so roles recorded only "
            "there may be missing.",
            [(2005, 2018)],
        ),
        (
            answering("shab.example.com", f"/publications/{LIVE[0][0]}/xml", 500),
            "Notices that could not be fetched, so are missing: 1.",
            [(2005, 2021), (2012, 2017)],
        ),
        (
            answering("shab.example.com", f"/publications/{LIVE[0][0]}/xml", 404),
            "Notices that could not be fetched, so are missing: 1.",
            [(2005, 2021), (2012, 2017)],
        ),
        (
            answering("shab-archive.example.com", "/archive/1000005/pdf", 404),
            "Notices that could not be fetched, so are missing: 1.",
            [(2005, 2021)],
        ),
        (
            answering(
                "shab.example.com", f"/publications/{LIVE[0][0]}/xml", 200, content=NO_COMPANY_XML
            ),
            "Notices skipped for naming no company to tie them to: 1.",
            [(2005, 2021), (2012, 2017)],
        ),
    ],
    ids=[
        "archive_listing_500",
        "live_listing_500",
        "notice_xml_500",
        "notice_xml_404",
        "archive_pdf_404",
        "notice_without_company",
    ],
)
async def test_a_reading_failure_keeps_the_rest_and_says_so(
    handler: Callable[[httpx2.Request], httpx2.Response], note: str, years: list[tuple[int, int]]
) -> None:
    result = await call(
        "find_persons", {"last_name": "Muster", "first_name": "Hans"}, handler=handler
    )

    found = contexts.PersonCandidates.model_validate(result.structured_content)
    assert [(c.first_year, c.last_year) for c in found.candidates] == years
    assert note in found.notes


def french_notice(number: int, uid: str, name: str) -> tuple[str, dict[str, object], bytes]:
    """A French notice that writes a compound surname and two given names with no comma."""
    return live(
        number,
        "2023-03-01",
        uid=uid,
        name=name,
        language="fr",
        text=f"{name}, à Basel, {uid}. Gérants: Muster Beispiel Alpha Beta, de Musterdorf, à "
        "Lausanne, gérant, avec signature individuelle.",
    )


@pytest.fixture
def compound_surname_notices(monkeypatch: pytest.MonkeyPatch) -> None:
    client, head = (
        french_notice(21, CLIENT_UID, "Example Client AG"),
        french_notice(22, HEAD_UID, "Example AG"),
    )
    for name in ('"Muster Beispiel, Alpha"', '"Muster Beispiel, Alpha" "Musterdorf"'):
        monkeypatch.setitem(LIVE_SEARCHES, name, [client])
    monkeypatch.setitem(LIVE_SEARCHES, HEAD_UID, [*LIVE[:2], head])
    for notice_id, _, xml in (client, head):
        monkeypatch.setitem(LIVE_XML, f"/publications/{notice_id}/xml", xml)


@pytest.mark.usefixtures("compound_surname_notices")
async def test_find_persons_finds_a_compound_surname_written_with_no_comma() -> None:
    result = await call("find_persons", {"last_name": "Muster Beispiel", "first_name": "Alpha"})

    found = contexts.PersonCandidates.model_validate(result.structured_content)
    assert [(c.last_name, c.first_names, c.origin) for c in found.candidates] == [
        ("Muster Beispiel", "Alpha Beta", "Musterdorf")
    ]
    assert found.unparsed == []


@pytest.mark.usefixtures("compound_surname_notices")
async def test_mandates_find_a_compound_surname_written_with_no_comma() -> None:
    result = await call(
        "get_person_mandates",
        {
            "last_name": "Muster Beispiel",
            "first_name": "Alpha",
            "origin": "Musterdorf",
            "residence": "Lausanne",
        },
    )

    mandates = contexts.PersonMandates.model_validate(result.structured_content)
    assert (mandates.last_name, mandates.first_names) == ("Muster Beispiel", "Alpha Beta")
    assert [m.company.name for m in mandates.mandates] == ["Example Client AG"]


@pytest.mark.usefixtures("compound_surname_notices")
async def test_board_history_splits_a_guessed_name_by_position() -> None:
    result = await call("get_board_history", {"uid": HEAD_UID})

    history = contexts.BoardHistory.model_validate(result.structured_content)
    assert ("Muster", "Beispiel Alpha Beta") in [
        (h.last_name, h.first_names) for h in history.holders
    ]


async def test_find_persons_quotes_a_notice_that_names_them_but_was_not_parsed() -> None:
    result = await call("find_persons", {"last_name": "Muster", "first_name": "Hans"})

    found = contexts.PersonCandidates.model_validate(result.structured_content)
    assert [(p.notice_id, p.company, p.text) for p in found.unparsed] == [
        (
            LIVE[2][0],
            "Example Client AG",
            f"Example Client AG, in Basel, {CLIENT_UID}. Die Unterschrift von Muster, Hans ist "
            "erloschen.",
        )
    ]


def error_text(result: CallToolResult) -> str:
    assert result.is_error
    return cast(TextContent, result.content[0]).text


async def test_board_history_names_a_company_zefix_does_not_know() -> None:
    unknown = uid_of(900)

    result = await call("get_board_history", {"uid": unknown})

    assert (
        error_text(result)
        == f"No company in Zefix has the UID {unknown}. Try search_companies by name."
    )


async def test_board_history_refuses_a_window_that_ends_before_it_starts() -> None:
    result = await call(
        "get_board_history", {"uid": HEAD_UID, "date_from": "2020-01-01", "date_to": "2019-01-01"}
    )

    assert error_text(result) == "date_from is after date_to."


async def test_board_history_cuts_the_holders_and_counts_them_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(BOARD_HISTORY, "MAX_HOLDERS", 1)

    result = await call("get_board_history", {"uid": HEAD_UID})

    history = contexts.BoardHistory.model_validate(result.structured_content)
    assert [h.last_name for h in history.holders] == ["Muster"]
    assert history.total_holders == 2


async def test_mandates_say_when_no_notice_names_the_person() -> None:
    result = await call(
        "get_person_mandates",
        {"last_name": "Beispiel", "first_name": "Zora", "origin": "Musterdorf"},
    )

    assert error_text(result) == (
        "The notices name no Zora Beispiel of Musterdorf. Call find_persons for the candidates, "
        "their origins and residences."
    )


async def test_mandates_say_so_when_zefix_deletions_leave_no_active_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    number, notice = (
        1000009,
        archived(
            1000009,
            "2005-05-01",
            f"Example Gone AG, in Bern. {ENTERED} Beispiel, Berta, von Beispielhausen, in Bern,",
            f"{BOARD}.",
            title="Example Gone AG, Bern",
            closing=NEW_CLOSING % GONE_UID,
        ),
    )
    monkeypatch.setitem(ARCHIVE, str(number), notice)
    for keyword in ('"Beispiel, Berta"', '"Beispiel, Berta" "Beispielhausen"'):
        monkeypatch.setitem(ARCHIVE_SEARCHES, keyword, [str(number)])
    monkeypatch.setitem(FIRMS[1], "deleteDate", "2012-06-30")

    result = await call(
        "get_person_mandates",
        {"last_name": "Beispiel", "first_name": "Berta", "origin": "Beispielhausen"},
    )

    assert error_text(result) == (
        f"No role of this person was active since {lookback_cutoff(10, date.today()).isoformat()}, "
        "once Zefix's deletions end their companies. People with no role active in the last 10 "
        "years: 1, not shown. PERSON_LOOKBACK_YEARS sets the cut."
    )


async def test_mandates_name_another_person_the_origin_fits_when_the_exact_origin_picks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for number, origin, residence in (
        (1000010, "Beispielhausen", "Bern"),
        (1000011, "Beispielhausen und Adorf", "Cdorf"),
    ):
        notice = archived(
            number,
            "2017-05-01",
            f"Example AG, in Zuerich, {HEAD_UID}. {ENTERED} Beispiel, Berta, von {origin},",
            f"in {residence}, {BOARD}.",
            title="Example AG, Zuerich",
            closing=NEW_CLOSING % HEAD_UID,
        )
        monkeypatch.setitem(ARCHIVE, str(number), notice)
    for keyword in ('"Beispiel, Berta"', '"Beispiel, Berta" "Beispielhausen"'):
        monkeypatch.setitem(ARCHIVE_SEARCHES, keyword, ["1000010", "1000011"])

    result = await call(
        "get_person_mandates",
        {"last_name": "Beispiel", "first_name": "Berta", "origin": "Beispielhausen"},
    )

    mandates = contexts.PersonMandates.model_validate(result.structured_content)
    assert mandates.origin == "Beispielhausen"
    assert (
        "Also fitting Berta Beispiel of Beispielhausen, though not by exactly that origin: 1. "
        "Berta, of Beispielhausen und Adorf, in Cdorf 2017-2017, 1 notices: pass origin "
        '"Beispielhausen und Adorf" or residence Cdorf.'
    ) in mandates.notes


async def test_mandates_name_the_notices_the_cap_left_unread_when_no_person_fits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("swiss_registry_mcp.contexts.persons.notices.MAX_REQUESTS", 7)

    result = await call(
        "get_person_mandates",
        {"last_name": "Muster", "first_name": "Hans", "origin": "Nowhere"},
    )

    assert error_text(result) == (
        "The notices name no Hans Muster of Nowhere. The cap on requests and time per call left "
        "up to 2 matching notices unread, so they may name them. Call find_persons for the "
        "candidates, their origins and residences."
    )


async def test_mandates_log_a_person_not_found_as_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        result = await call(
            "get_person_mandates",
            {"last_name": "Muster", "first_name": "Hans", "origin": "Nowhere"},
        )

    assert error_text(result).startswith("The notices name no Hans Muster of Nowhere.")
    assert [
        record.levelno for record in caplog.records if record.getMessage() == "Tool call failed"
    ] == [logging.WARNING]


async def test_mandates_cut_the_unparsed_passages_at_the_maximum_and_say_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("swiss_registry_mcp.contexts.persons.passages.MAX_PASSAGES", 0)
    monkeypatch.setattr(PERSON_MANDATES, "MAX_PASSAGES", 0)

    mandates = await mandates_of_hans()

    assert mandates.unparsed == []
    assert "Passages cut from `unparsed`: 1." in mandates.notes


def entered(
    first_name: str,
    *,
    residence: str | None,
    published: str,
    uid: str = "000000001",
    origin: str | None = "Adorf",
    left: bool = False,
    last_name: str = "Muster",
    notice_id: str | None = None,
    company_name: str = "Example AG",
    chid: str | None = None,
) -> PersonEvent:
    return PersonEvent(
        entry=PersonEntry(
            last_name=last_name,
            first_name=first_name,
            origin=origin,
            residence=residence,
            role=BOARD,
            on_board=True,
            change="left" if left else "entered",
        ),
        published=date.fromisoformat(published),
        notice_id=notice_id or f"{uid}-{published}-{first_name}",
        language="de",
        company=ArchiveCompany(register_id=chid, title=f"{company_name}, Bern")
        if chid
        else LiveCompany(uid=uid, name=company_name),
    )


def test_a_short_name_joins_the_long_one_that_shares_its_residence_in_time() -> None:
    events = [
        entered("Hans", residence="Bern", published="2015-01-01"),
        entered("Hans R.", residence="Bern", published="2015-06-01"),
        entered("Hans Rudolf", residence="Bern", published="2016-01-01"),
        entered("Hans Rudolf", residence="Bern", published="2020-01-01"),
    ]

    [person] = candidates(events, "Muster", "Hans")

    assert person.first_names == "Hans Rudolf"
    assert person.name_variants == ["Hans", "Hans R.", "Hans Rudolf"]
    assert "'Hans' joined to 'Hans Rudolf': same origin, residence Bern 2015-2016" in person.joins


@pytest.mark.parametrize(
    ("short", "long", "people"),
    [("Zürich", "Zurich", 1), ("Adorf (Zürich)", "Zurich", 1), ("Adorf (Bern)", "Bdorf (Bern)", 2)],
)
def test_a_short_name_shares_a_residence_written_with_or_without_diacritics(
    short: str, long: str, people: int
) -> None:
    events = [
        entered("Hans", residence=short, published="2015-01-01"),
        entered("Hans Rudolf", residence=long, published="2015-06-01"),
    ]

    found = candidates(events, "Muster", "Hans")

    assert len(found) == people
    assert [join for c in found for join in c.joins] == (
        [f"'Hans' joined to 'Hans Rudolf': same origin, residence {short} 2015-2015"]
        if people == 1
        else []
    )


def test_one_name_two_companies_write_with_and_without_diacritics_stays_one_person() -> None:
    events = [
        entered("Hans", residence=place, published=day, uid=uid)
        for uid, place in (("000000001", "Zürich"), ("000000002", "Zurich"))
        for day in ("2015-01-01", "2016-01-01")
    ]

    found = candidates(events, "Muster", "Hans")

    assert [[r.place for r in c.residences] for c in found] == [["Zürich", "Zurich"]]


def test_a_short_name_inside_the_long_one_s_years_but_no_notice_near_stays_apart() -> None:
    events = [
        entered("Hans Rudolf", residence="Bern", published="2010-01-01"),
        entered("Hans Rudolf", residence="Bern", published="2020-01-01"),
        entered("Hans", residence="Bern", published="2015-01-01"),
    ]

    found = {c.first_names: c.possible_conflation for c in candidates(events, "Muster", "Hans")}

    assert found == {
        "Hans Rudolf": ["Hans, of Adorf, in Bern 2015-2015"],
        "Hans": ["Hans Rudolf, of Adorf, in Bern 2010-2020"],
    }


def test_a_join_names_the_residence_whose_notices_are_a_year_apart() -> None:
    events = [
        entered("Hans", residence="Bern", published="2015-01-01"),
        entered("Hans", residence="Thun", published="2016-01-01"),
        entered("Hans Rudolf", residence="Bern", published="2010-01-01"),
        entered("Hans Rudolf", residence="Bern", published="2020-01-01"),
        entered("Hans Rudolf", residence="Thun", published="2016-06-01"),
    ]

    [person] = candidates(events, "Muster", "Hans")

    assert person.joins == ["'Hans' joined to 'Hans Rudolf': same origin, residence Thun 2016-2016"]


def test_origins_are_sets_of_places_and_a_subset_joins_only_in_a_shared_residence() -> None:
    events = [
        entered("Hans", residence="Bern", published="2015-01-01", origin="Adorf und Bdorf"),
        entered("Hans", residence="Zuerich", published="2018-01-01", origin="Bdorf und Adorf"),
        entered("Hans", residence="Zuerich", published="2019-01-01", origin="Adorf"),
        entered("Hans", residence="Basel", published="2019-01-01", origin="Bdorf"),
    ]

    found = candidates(events, "Muster", "Hans")

    assert [(c.origin_variants, c.joins) for c in found] == [
        (
            ["Adorf und Bdorf", "Bdorf und Adorf", "Adorf"],
            [
                "origin 'Adorf' joined to 'Adorf und Bdorf': same given names, residence "
                "Zuerich 2018-2019"
            ],
        ),
        (["Bdorf"], []),
    ]


def test_two_full_lists_of_given_names_never_join() -> None:
    events = [
        entered("Hans Peter", residence="Bern", published="2015-01-01"),
        entered("Hans Rudolf", residence="Zuerich", published="2015-06-01"),
    ]

    found = candidates(events, "Muster", "Hans")

    assert [(c.first_names, c.possible_conflation, c.possible_split) for c in found] == [
        ("Hans Peter", [], []),
        ("Hans Rudolf", [], []),
    ]


def test_a_father_and_son_in_one_village_each_name_the_other_as_a_possible_conflation() -> None:
    events = [
        entered("Hans Peter", residence="Adorf", published="2010-01-01"),
        entered("Hans Peter", residence="Adorf", published="2020-01-01"),
        entered("Hans Rudolf", residence="Adorf", published="2015-01-01"),
    ]

    found = {c.first_names: c.possible_conflation for c in candidates(events, "Muster", "Hans")}

    assert found == {
        "Hans Peter": ["Hans Rudolf, of Adorf, in Adorf 2015-2015"],
        "Hans Rudolf": ["Hans Peter, of Adorf, in Adorf 2010-2020"],
    }


@pytest.mark.parametrize("order", [1, -1])
def test_a_short_name_that_fits_father_and_son_in_one_village_joins_neither(order: int) -> None:
    events = [
        entered("Hans Peter", residence="Adorf", published="2010-01-01"),
        entered("Hans Peter", residence="Adorf", published="2020-01-01"),
        entered("Hans Rudolf", residence="Adorf", published="2015-01-01"),
        entered("Hans", residence="Adorf", published="2016-01-01"),
    ][::order]

    found = {
        c.first_names: len(c.possible_conflation) for c in candidates(events, "Muster", "Hans")
    }

    assert found == {"Hans Peter": 2, "Hans Rudolf": 2, "Hans": 2}


def test_a_move_a_return_and_a_late_company_keep_one_person() -> None:
    events = [
        entered("Hans", residence="Zuerich", published="2010-03-01", uid="000000001"),
        entered("Hans", residence="Bern", published="2011-03-01", uid="000000002"),
        entered("Hans", residence="Zuerich", published="2012-03-01", uid="000000001"),
        entered("Hans", residence="Zuerich", published="2015-03-01", uid="000000003"),
        entered("Hans", residence="Bern", published="2016-03-01", uid="000000002"),
    ]

    assert len(candidates(events, "Muster", "Hans")) == 1


@pytest.mark.parametrize(
    ("listed", "people"),
    [
        # A move within one year, the old residence from one company, the new from another.
        ([("Zuerich", "2014-02-01", "1"), ("Bern", "2014-10-01", "2")], 1),
        # A move in December, the old residence printed late the next November.
        (
            [
                ("Zuerich", "2010-03-01", "1"),
                ("Bern", "2014-12-01", "2"),
                ("Bern", "2015-03-01", "3"),
                ("Zuerich", "2015-11-01", "1"),
            ],
            1,
        ),
        # A move and a return, the new residence in one notice only.
        (
            [
                ("Zuerich", "2012-01-01", "1"),
                ("Bern", "2012-06-01", "2"),
                ("Zuerich", "2015-03-01", "1"),
            ],
            1,
        ),
        # A move and a return, the two listed by two companies in one year.
        (
            [
                ("Zuerich", "2012-01-01", "1"),
                ("Bern", "2012-06-01", "2"),
                ("Bern", "2013-01-01", "2"),
                ("Zuerich", "2015-03-01", "1"),
            ],
            2,
        ),
        # A move the next year, the old residence printed by another company that year.
        (
            [
                ("Zuerich", "2014-02-01", "1"),
                ("Bern", "2015-01-10", "2"),
                ("Zuerich", "2015-06-01", "3"),
            ],
            1,
        ),
        # The old residence printed two years late, in a year another company lists the new.
        (
            [
                ("Zuerich", "2014-02-01", "1"),
                ("Bern", "2015-01-10", "2"),
                ("Bern", "2017-01-10", "2"),
                ("Zuerich", "2017-03-01", "3"),
            ],
            2,
        ),
        # Two places that keep alternating, years apart.
        (
            [
                ("Zuerich", "2010-02-01", "1"),
                ("Bern", "2010-06-01", "2"),
                ("Zuerich", "2012-03-01", "1"),
                ("Bern", "2014-05-01", "2"),
            ],
            2,
        ),
    ],
)
def test_two_residences_listed_in_one_year_split_a_person_unless_one_is_a_move(
    listed: list[tuple[str, str, str]], people: int
) -> None:
    events = [
        entered("Hans", residence=place, published=day, uid=company.rjust(9, "0"))
        for place, day, company in listed
    ]

    assert len(candidates(events, "Muster", "Hans")) == people


@pytest.mark.parametrize(("notices", "people"), [(1, 1), (2, 2)])
def test_two_entries_of_one_notice_count_as_one_notice_at_their_residence(
    notices: int, people: int
) -> None:
    events = [
        entered("Hans", residence=place, published=f"2015-0{day}-01", uid=uid, left=left)
        for place, uid in (("Bern", "000000001"), ("Zuerich", "000000002"))
        for day in range(1, notices + 1)
        for left in (False, True)
    ]

    assert len(candidates(events, "Muster", "Hans")) == people


def test_a_move_keeps_one_person_through_late_exit_notices_and_one_stray_residence() -> None:
    events = [
        entered("Hans", residence="Bern", published="2005-01-01", uid="000000001"),
        entered("Hans", residence="Bern", published="2012-01-01", uid="000000002"),
        entered("Hans", residence="Zuerich", published="2017-10-01", uid="000000003"),
        entered("Hans", residence="Zuerich", published="2019-02-01", uid="000000004"),
        entered("Hans", residence="Bern", published="2019-03-01", uid="000000001", left=True),
        entered("Hans", residence="Bern", published="2019-11-01", uid="000000002", left=True),
        entered("Hans", residence="Adorf", published="2019-12-01", uid="000000006"),
        entered("Hans", residence="Zuerich", published="2023-01-01", uid="000000005"),
    ]

    assert [c.label for c in candidates(events, "Muster", "Hans")] == [
        "Hans, of Adorf, in Bern 2005-2019, Zuerich 2017-2023, Adorf 2019-2019"
    ]


@pytest.mark.parametrize(
    "title",
    [
        "Muster AG, Adorf, (neu) Beispiel AG, Bdorf",
        "Muster SA, Adorf, (nouveau) Beispiel AG, Bdorf",
        "Muster Sagl, Adorf, (nuovo) Beispiel AG, Bdorf",
    ],
)
def test_an_archive_title_after_a_rename_gives_the_new_name(title: str) -> None:
    assert ArchiveCompany(register_id="02030000000", title=title).name == "Beispiel AG"


def test_people_of_one_name_and_origin_left_apart_name_each_other_as_possible_splits() -> None:
    events = [
        entered("Hans", residence="Zuerich", published="2012-01-01", uid="000000003"),
        entered("Hans", residence="Zuerich", published="2020-08-27", uid="000000003"),
        entered("Hans", residence="Zuerich", published="2023-05-26", uid="000000004"),
        entered("Hans", residence="Bern", published="2019-04-01", uid="000000001"),
        entered("Hans", residence="Bern", published="2020-01-15", uid="000000002"),
        entered("Hans", residence="Bern", published="2022-07-18", uid="000000001"),
        entered(
            "Hans",
            residence="Thun",
            published="2023-06-20",
            uid="000000005",
            company_name="Beispiel Bau AG",
        ),
    ]

    found = {c.label: c.possible_split for c in candidates(events, "Muster", "Hans")}

    zuerich = "Hans, of Adorf, in Zuerich 2012-2023"
    bern = "Hans, of Adorf, in Bern 2019-2022"
    thun = "Hans, of Adorf, in Thun 2023-2023"
    assert found == {zuerich: [bern, thun], bern: [zuerich, thun], thun: [zuerich, bern]}


@pytest.mark.parametrize(
    ("first", "second", "people"),
    [("Adorf (Bdorf)", "Bdorf", 1), ("Adorf (Bdorf)", "Adorf", 1), ("Adorf (ZH)", "Cdorf (ZH)", 2)],
)
def test_a_village_written_with_its_municipality_is_the_same_place(
    first: str, second: str, people: int
) -> None:
    events = [
        entered("Hans", residence=place, published=day, uid=uid)
        for place, uid in ((first, "000000001"), (second, "000000002"))
        for day in ("2010-01-01", "2012-01-01")
    ]

    assert len(candidates(events, "Muster", "Hans")) == people


@pytest.mark.parametrize(("bern_uid", "people"), [("000000003", 3), ("000000001", 2)])
def test_a_municipality_written_alone_does_not_join_two_of_its_villages(
    bern_uid: str, people: int
) -> None:
    events = [
        *(
            entered("Hans", residence=place, published=f"{year}-0{month}-01", uid=uid)
            for place, uid, month in (
                ("Adorf (Bern)", "000000001", 1),
                ("Bdorf (Bern)", "000000002", 3),
            )
            for year in (2010, 2012)
        ),
        entered("Hans", residence="Bern", published="2011-01-01", uid=bern_uid),
    ]

    assert len(candidates(events, "Muster", "Hans")) == people


def test_a_municipality_written_alone_does_not_chain_two_of_its_villages_into_one_person() -> None:
    events = [
        entered(name, residence=place, published=day, uid=uid)
        for name, place, uid in (
            ("Hans", "Adorf (Bern)", "000000001"),
            ("Hans Rudolf", "Bern", "000000002"),
            ("Hans Rudolf Peter", "Bdorf (Bern)", "000000003"),
        )
        for day in ("2015-01-01", "2015-06-01")
    ]

    assert sorted(
        sorted(place.place for place in c.residences) for c in candidates(events, "Muster", "Hans")
    ) == [["Adorf (Bern)"], ["Bdorf (Bern)"], ["Bern"]]


@pytest.mark.parametrize(
    ("villager", "newcomer"), [("Hans", "Hans Rudolf"), ("Hans Rudolf", "Hans")]
)
def test_a_join_through_a_municipality_adds_no_village_to_a_group_holding_two_of_them(
    villager: str, newcomer: str
) -> None:
    events = [
        *(
            entered(villager, residence=place, published=day)
            for place, day in (
                ("Adorf (Bern)", "2010-01-01"),
                ("Bdorf (Bern)", "2012-01-01"),
                ("Bern", "2015-01-01"),
            )
        ),
        entered(newcomer, residence="Cdorf (Bern)", published="2015-06-01", uid="000000002"),
    ]

    assert sorted(
        sorted(place.place for place in c.residences) for c in candidates(events, "Muster", "Hans")
    ) == [["Adorf (Bern)", "Bdorf (Bern)", "Bern"], ["Cdorf (Bern)"]]


@pytest.mark.parametrize(("residence", "owner"), [("Bern", "Bern"), ("Basel", None)])
def test_an_exit_without_origin_at_a_company_of_two_people_goes_to_the_one_living_there(
    residence: str, owner: str | None
) -> None:
    held = [
        entered("Hans", residence=place, published=day, origin=origin)
        for place, origin in (("Bern", "Adorf"), ("Zuerich", "Cdorf"))
        for day in ("2010-01-01", "2011-01-01")
    ]
    left = entered("Hans", residence=residence, published="2015-01-01", left=True, origin=None)

    groups, unclaimed = people([*held, left])

    owners = [group[0].entry.residence for group in groups if left in group]
    assert (owners, unclaimed) == (([owner], []) if owner else ([], [left]))


@pytest.mark.parametrize(
    ("held", "residence", "owner"),
    [
        (("Neudorf (Bern)",), "Bern", "Neudorf (Bern)"),
        (("Neudorf (Bern)",), "Altdorf (Bern)", None),
        (("Neudorf (Bern)",), None, None),
        (("Neudorf (Bern)", "Zuerich"), "Bern", "Neudorf (Bern)"),
        (("Adorf (Bern)", "Bdorf (Bern)"), "Bern", None),
        (("Adorf (Bern)", "Bdorf (Bern)"), "Adorf (Bern)", "Adorf (Bern)"),
    ],
)
def test_an_exit_without_origin_matches_a_residence_as_joins_do(
    held: tuple[str, ...], residence: str | None, owner: str | None
) -> None:
    holders = [
        entered("Hans Rudolf", residence=place, published=day, origin=origin)
        for place, origin in zip(held, ("Adorf", "Cdorf"), strict=False)
        for day in ("2010-01-01", "2011-01-01")
    ]
    left = entered("Hans", residence=residence, published="2012-01-01", left=True, origin=None)

    groups, unclaimed = people([*holders, left])

    owners = [group[0].entry.residence for group in groups if left in group]
    assert (owners, unclaimed) == (([owner], []) if owner else ([], [left]))


@pytest.mark.parametrize(
    ("held", "leaving", "claimed"),
    [
        (("Hans Rudolf",), ("Hans R.", None), False),
        (("Hans Rudolf",), ("Hans R.", "Bern"), True),
        (("Hans Rudolf",), ("Hans Rudolf", None), True),
        (("Hans Rudolf", "Hans R."), ("Hans R.", None), True),
        (("Hans",), ("Hans Rudolf", None), False),
        (("Hans",), ("Hans Rudolf", "Bern"), True),
        (("Hans R.",), ("Hans Rudolf", None), False),
    ],
)
def test_an_unplaced_exit_in_another_form_of_the_name_needs_a_residence_or_that_variant(
    held: tuple[str, ...], leaving: tuple[str, str | None], claimed: bool
) -> None:
    name, residence = leaving
    holders = [
        entered(name, residence="Bern", published=f"{year}-01-01")
        for name in held
        for year in (2010, 2011)
    ]
    left = entered(name, residence=residence, published="2012-01-01", left=True, origin=None)

    groups, unclaimed = people([*holders, left])

    assert ([len(group) for group in groups if left in group], unclaimed) == (
        ([2 * len(held) + 1], []) if claimed else ([], [left])
    )


@pytest.mark.parametrize(
    ("names", "count"),
    [
        (("H.-R.", "P.-S."), 2),
        (("H.-R.", "H.-P."), 2),
        (("H.-R.", "Hans-Rudolf"), 1),
        (("H.-R.", "Heinz"), 2),
        (("H.-R.", "Hans Peter"), 2),
        (("H.", "Hans-Rudolf"), 1),
    ],
)
def test_hyphenated_initials_are_compared_part_by_part(names: tuple[str, str], count: int) -> None:
    events = [
        entered(name, residence="Bern", published=day)
        for name, day in zip(names, ("2010-01-01", "2010-06-01"), strict=True)
    ]

    groups, _ = people(events)

    assert len(groups) == count


def test_a_company_whose_first_notice_is_an_exit_may_keep_printing_the_old_residence() -> None:
    events = [
        entered("Hans", residence="Zuerich", published="2010-01-01", uid="000000001"),
        entered("Hans", residence="Zuerich", published="2012-01-01", uid="000000002"),
        entered("Hans", residence="Bern", published="2015-01-01", uid="000000003"),
        entered("Hans", residence="Bern", published="2016-01-01", uid="000000004"),
        entered("Hans", residence="Zuerich", published="2016-06-01", uid="000000005", left=True),
        entered("Hans", residence="Zuerich", published="2017-03-01", uid="000000005"),
        entered("Hans", residence="Bern", published="2017-06-01", uid="000000003"),
    ]

    assert len(candidates(events, "Muster", "Hans")) == 1


def test_an_archive_notice_naming_its_company_by_ch_id_goes_to_that_company_s_person() -> None:
    cafe = "Beispiel Cafe AG"
    events = [
        entered("Hans", residence="Zuerich", published="2012-01-01", uid="000000003"),
        entered("Hans", residence="Zuerich", published="2020-08-27", uid="000000003"),
        entered("Hans", residence="Zuerich", published="2023-05-26", uid="000000004"),
        entered("Hans", residence="Bern", published="2019-04-01", company_name=cafe),
        entered("Hans", residence="Bern", published="2020-01-15", uid="000000002"),
        entered("Hans", residence="Bern", published="2022-07-18", company_name=cafe),
        entered(
            "Hans", residence="Thun", published="2010-11-29", chid="02030000000", company_name=cafe
        ),
    ]

    assert [c.label for c in candidates(events, "Muster", "Hans")] == [
        "Hans, of Adorf, in Thun 2010-2010, Bern 2019-2022",
        "Hans, of Adorf, in Zuerich 2012-2023",
    ]


def test_two_people_of_one_name_and_origin_listed_in_two_places_in_one_year_are_two() -> None:
    events = [
        entered("Hans", residence="Zuerich", published="2012-01-01", uid="000000003"),
        entered("Hans", residence="Thun", published="2016-01-01", uid="000000001"),
        entered("Hans", residence="Bern", published="2019-04-01", uid="000000001"),
        entered("Hans", residence="Bern", published="2020-01-15", uid="000000002"),
        entered("Hans", residence="Zuerich", published="2020-08-27", uid="000000003"),
        entered("Hans", residence="Bern", published="2022-07-18", uid="000000001"),
        entered("Hans", residence="Zuerich", published="2023-05-26", uid="000000004"),
        entered("Hans Peter", residence="Zuerich", published="2014-01-01", uid="000000005"),
        entered("Hans Peter", residence="Bern", published="2021-01-01", uid="000000006"),
    ]

    assert [c.label for c in candidates(events, "Muster", "Hans")] == [
        "Hans, of Adorf, in Thun 2016-2016, Bern 2019-2022",
        "Hans, of Adorf, in Zuerich 2012-2023",
        "Hans Peter, of Adorf, in Zuerich 2014-2014, Bern 2021-2021",
    ]


def test_a_variant_that_shares_no_residence_in_time_stays_apart_as_a_possible_split() -> None:
    events = [
        entered("Hans Rudolf", residence="Bern", published="2010-01-01"),
        entered("Hans Rudolf", residence="Zuerich", published="2014-01-01"),
        entered("Hans", residence="Zuerich", published="2018-01-01"),
    ]

    found = candidates(events, "Muster", "Hans")

    assert [(c.first_names, c.possible_split) for c in found] == [
        ("Hans Rudolf", ["Hans, of Adorf, in Zuerich 2018-2018"]),
        ("Hans", ["Hans Rudolf, of Adorf, in Bern 2010-2010, Zuerich 2014-2014"]),
    ]


def test_origins_match_without_case_or_diacritics_and_keep_their_spelling() -> None:
    events = [
        entered("Hans", residence="Bern", published="2010-01-01", origin="Neuchâtel und Zürich"),
        entered("Hans", residence="Basel", published="2018-01-01", origin="zurich, NEUCHATEL"),
    ]

    [person] = candidates(events, "Muster", "Hans")

    assert person.origin_variants == ["Neuchâtel und Zürich", "zurich, NEUCHATEL"]


def test_two_exits_on_one_day_are_one_period() -> None:
    exits = [
        entered("Hans", residence="Bern", published="2010-01-01", left=True, notice_id=notice_id)
        for notice_id in ("branch", "head")
    ]

    periods = build_periods(exits, None)

    assert [(p.from_date, p.to_date, p.ended_by) for p in periods] == [
        (None, date(2010, 1, 1), "exit_notice")
    ]


@pytest.mark.parametrize("last_name", ["Beispiel", "Muster", "Beispiel née Muster"])
def test_a_married_name_with_the_birth_name_is_found_by_either(last_name: str) -> None:
    married = entered(
        "Anna", residence="Bern", published="2010-01-01", last_name="Beispiel née Muster"
    )

    [person] = candidates([married], last_name, "Anna")

    assert person.last_name == "Beispiel née Muster"


def test_the_ambiguity_error_says_what_picks_each_person_out_or_that_nothing_does() -> None:
    events = [
        entered("Hans Peter", residence="Bern", published="2010-01-01"),
        entered("Hans Peter", residence="Thun", published="2015-01-01"),
        entered("Hans Rudolf", residence="Bern", published="2012-01-01", uid="000000002"),
        entered("Hans", residence="Bern", published="2020-01-01", uid="000000003"),
    ]

    with pytest.raises(PersonNotFoundError) as error:
        _choose(
            candidates(events, "Muster", "Hans"),
            "Hans Muster",
            origin="Adorf",
            residence="Bern",
            unread=0,
        )

    assert str(error.value).split(" fit, ")[1].split(". 1. ")[1:] == [
        "Hans Peter, of Adorf, in Bern 2010-2010, Thun 2015-2015, 2 notices: pass first_name "
        '"Hans Peter" or residence Thun. 2. Hans, of Adorf, in Bern 2020-2020, 1 notices: no '
        "first_name or residence picks them out from the others. 3. Hans Rudolf, of Adorf, in "
        'Bern 2012-2012, 1 notices: pass first_name "Hans Rudolf".'
    ]


def test_a_residence_picks_between_people_and_matches_a_place_in_parentheses() -> None:
    found = candidates(
        [
            entered("Hans Peter", residence="Neudorf (Bdorf)", published="2010-01-01"),
            entered("Hans Rudolf", residence="Thun", published="2012-01-01", uid="000000002"),
        ],
        "Muster",
        "Hans",
    )

    def choose(residence: str) -> str:
        return _choose(found, "Hans Muster", origin="Adorf", residence=residence, unread=0).label

    assert choose("Bdorf") == "Hans Peter, of Adorf, in Neudorf (Bdorf) 2010-2010"
    assert choose("Neudorf (Bdorf)") == choose("Bdorf")
    with pytest.raises(
        PersonNotFoundError,
        match="fit, and the notices do not say which is meant. None lives in Cdorf. 1. ",
    ):
        choose("Cdorf")
    assert (
        _choose(found[:1], "Hans Muster", origin="Adorf", residence="Cdorf", unread=0) == found[0]
    )


def test_the_one_person_whose_origin_is_exactly_the_one_asked_for_is_chosen() -> None:
    events = [
        entered("Hans", residence="Bern", published="2010-01-01", origin="Adorf und Bdorf"),
        entered("Hans", residence="Bern", published="2012-01-01", origin="Adorf", uid="000000002"),
        entered(
            "Hans", residence="Bern", published="2014-01-01", origin="Bdorf und Cdorf", uid="3"
        ),
    ]
    found = candidates(events, "Muster", "Hans")

    chosen = _choose(found, "Hans Muster", origin="Bdorf und Adorf", residence=None, unread=0)

    assert chosen.origin == "Adorf und Bdorf"
    with pytest.raises(PersonNotFoundError, match='pass origin "Adorf und Bdorf"'):
        _choose(
            [c for c in found if c.origin != "Adorf"],
            "Hans Muster",
            origin="Bdorf",
            residence=None,
            unread=0,
        )


def test_the_lookback_keeps_a_person_with_one_recent_role_and_hides_warnings_of_the_others() -> (
    None
):
    events = [
        entered("Hans Peter", residence="Bern", published="2005-01-01"),
        entered("Hans Peter", residence="Bern", published="2008-01-01", left=True),
        entered("Hans Rudolf", residence="Bern", published="2006-01-01", uid="000000002"),
    ]
    found = candidates(events, "Muster", "Hans")

    assert found[0].possible_conflation
    shown, hidden = within_lookback(found, date(2009, 1, 1))

    assert ([c.first_names for c in shown], hidden) == (["Hans Rudolf"], 1)
    assert shown[0].possible_conflation == []
    assert within_lookback(found, date(2008, 1, 1))[1] == 0


def test_a_deletion_before_a_period_opens_does_not_end_it() -> None:
    periods = build_periods(
        [entered("Hans", residence="Bern", published="2012-01-01")], date(2010, 1, 1)
    )

    assert [(p.from_date, p.to_date, p.ended_by) for p in periods] == [
        (date(2012, 1, 1), None, None)
    ]


def test_a_second_exit_after_a_closed_period_is_an_exit_only_period() -> None:
    joined = entered("Hans", residence="Bern", published="2005-01-01")
    left = [
        entered("Hans", residence="Bern", published=f"{year}-01-01", left=True)
        for year in (2010, 2015)
    ]

    periods = build_periods([joined, *left], None)

    assert [(p.from_date, p.to_date, p.ended_by) for p in periods] == [
        (date(2005, 1, 1), date(2010, 1, 1), "exit_notice"),
        (None, date(2015, 1, 1), "exit_notice"),
    ]


def placed(
    number: int, day: str, name: str, *, origin: str | None, residence: str | None
) -> PersonEvent:
    last_name, first_name = name.split(", ")
    return entered(
        first_name,
        residence=residence,
        published=day,
        origin=origin,
        last_name=last_name,
        notice_id=str(number),
    )


def test_people_joins_each_last_name_apart_in_the_order_of_one_list() -> None:
    events = [
        placed(1, "2013-01-01", "Muster, Hans", origin="Adorf", residence="Bdorf"),
        placed(2, "2012-01-01", "Beispiel, Anna Maria", origin="Cdorf", residence="Edorf"),
        placed(3, "2012-01-01", "Muster, Peter", origin="Adorf", residence="Bdorf"),
        placed(4, "2013-01-01", "Beispiel, Anna", origin="Cdorf", residence="Edorf"),
        placed(5, "2014-01-01", "Muster, Hans Rudolf", origin="Adorf", residence="Bdorf"),
        placed(6, "2015-01-01", "Muster, Hans", origin="Adorf und Fdorf", residence="Bdorf"),
        placed(7, "2016-01-01", "Beispiel, Anna", origin="Cdorf", residence=None),
    ]

    groups, unclaimed = people(events)

    assert ([[e.notice_id for e in group] for group in groups], unclaimed) == (
        [["1", "5", "6"], ["4", "2", "7"], ["3"]],
        [],
    )


def test_people_joins_many_short_and_long_names_quickly() -> None:
    events = [
        placed(number, "2020-01-01", f"Muster{suffix}, {first}", origin="Adorf", residence="Bdorf")
        for number, (suffix, first) in enumerate(
            (f"{a}{b}", first)
            for a in "abcdefghij"
            for b in "abcdefghijklmnopqrst"
            for first in ("Hans", "Hans Rudolf")
        )
    ]
    start = time.perf_counter()

    groups, _ = people(events)

    assert (len(events), len(groups)) == (400, 200)
    assert time.perf_counter() - start < 5


async def test_board_history_names_a_holder_written_with_initials_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initials = live(
        12,
        "2019-03-01",
        uid=HEAD_UID,
        name="Example AG",
        text=f"Example AG, in Zuerich, {HEAD_UID}. {ENTERED} Beispiel, H.-R., von Adorf, in "
        f"Basel, {BOARD}.",
    )
    monkeypatch.setitem(LIVE_SEARCHES, HEAD_UID, [initials])
    monkeypatch.setitem(LIVE_XML, f"/publications/{initials[0]}/xml", initials[2])

    result = await call("get_board_history", {"uid": HEAD_UID})

    history = contexts.BoardHistory.model_validate(result.structured_content)
    assert [(h.last_name, h.first_names) for h in history.holders if h.origin == "Adorf"] == [
        ("Beispiel", "H.-R.")
    ]


async def test_a_budget_gates_retries_only_inside_its_call() -> None:
    with Budget():
        assert RETRY_GATE.get() is not None
    assert RETRY_GATE.get() is None

    with pytest.raises(UpstreamError), Budget():
        raise UpstreamError("failed")
    assert RETRY_GATE.get() is None


async def test_the_time_limit_cuts_a_slow_reading_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slow = expire_once_the_slow_read_is_alone(*watch_timeouts(monkeypatch))

    async with asyncio.timeout(10):
        result = await call(
            "find_persons", {"last_name": "Muster", "first_name": "Hans"}, handler=slow
        )

    found = contexts.PersonCandidates.model_validate(result.structured_content)
    assert found.notices_read == 8
    assert (
        "The cap of 250 requests and 45 seconds per call left up to 1 matching notices unread, so "
        "roles they record may be missing." in found.notes
    )
    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_board_history_drops_archive_rows_after_date_to_even_if_the_archive_lists_them() -> (
    None
):
    def ignoring_the_end(request: httpx2.Request) -> httpx2.Response:
        url = request.url.copy_remove_param("publicationDate.end")
        return fake(httpx2.Request(request.method, url, content=request.content))

    result = await call(
        "get_board_history",
        {"uid": HEAD_UID, "date_to": "2010-01-01"},
        handler=ignoring_the_end,
        lookback_years=20,
    )

    history = contexts.BoardHistory.model_validate(result.structured_content)
    assert [
        (h.last_name, [(p.from_date, p.to_date) for p in h.periods]) for h in history.holders
    ] == [
        ("Beispiel", [(date(2005, 3, 1), None)]),
        ("Muster", [(date(2005, 3, 1), None)]),
    ]


@pytest.mark.parametrize("later_read", ["complete", "cut_short"])
async def test_board_history_decides_the_lookback_with_the_exits_after_date_to(
    later_read: str,
) -> None:
    def failing_later_listings(request: httpx2.Request) -> httpx2.Response:
        params = request.url.params
        later = "publicationDate.start" in params or (
            request.url.path.endswith("/archive/public") and "publicationDate.end" not in params
        )
        return httpx2.Response(500) if later else fake(request)

    handler = fake if later_read == "complete" else failing_later_listings
    result = await call(
        "get_board_history", {"uid": HEAD_UID, "date_to": "2010-01-01"}, handler=handler
    )

    history = contexts.BoardHistory.model_validate(result.structured_content)
    holders = [
        (h.last_name, [(p.from_date, p.to_date) for p in h.periods]) for h in history.holders
    ]
    if later_read == "complete":
        assert holders == [("Muster", [(date(2005, 3, 1), date(2016, 4, 1))])]
        assert AFTER_WINDOW_NOTE not in history.notes
        assert lookback_note(1, 10, "Holders") in history.notes
    else:
        assert holders == [
            ("Beispiel", [(date(2005, 3, 1), None)]),
            ("Muster", [(date(2005, 3, 1), None)]),
        ]
        assert [AFTER_WINDOW_NOTE in history.notes, LATER_CUT_NOTE in history.notes] == [
            False,
            True,
        ]


def watch_timeouts(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[set[asyncio.Timeout], set[Budget]]:
    """The running timeouts of every budget, and the budgets, for a test to expire at will."""
    running: set[asyncio.Timeout] = set()
    budgets: set[Budget] = set()
    real_timeout = Budget.timeout

    @asynccontextmanager
    async def watched(budget: Budget) -> AsyncGenerator[None]:
        budgets.add(budget)
        async with real_timeout(budget) as cut:
            running.add(cut)
            try:
                yield
            finally:
                running.discard(cut)

    monkeypatch.setattr(Budget, "timeout", watched)
    return running, budgets


def expire_once_the_slow_read_is_alone(
    running: set[asyncio.Timeout], budgets: set[Budget]
) -> Callable[[httpx2.Request], Coroutine[None, None, httpx2.Response]]:
    """A handler whose read of the first live notice ends the time once every other read is done."""

    async def slow(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith(f"/publications/{LIVE[0][0]}/xml"):
            await asyncio.sleep(0)
            while len(running) > 1:
                await asyncio.sleep(0.01)
            now = asyncio.get_running_loop().time()
            for budget in budgets:
                budget.ends = now
            for cut in running:
                cut.reschedule(now)
            await asyncio.sleep(30)
        return fake(request)

    return slow


async def test_mandates_leave_the_zefix_lookups_the_time_limit_cuts_unchecked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    running, _ = watch_timeouts(monkeypatch)

    async def expire_at_the_first_zefix_request(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/firm/search.json"):
            for cut in running:
                cut.reschedule(asyncio.get_running_loop().time())
            await asyncio.sleep(30)
        return fake(request)

    async with asyncio.timeout(30):
        result = await call(
            "get_person_mandates",
            HANS_ARGS,
            handler=expire_at_the_first_zefix_request,
        )

    mandates = contexts.PersonMandates.model_validate(result.structured_content)
    assert (
        "The cap of 250 requests and 45 seconds per call left 4 companies unchecked in Zefix: no "
        "deletion ends their roles, and their notices by CH-ID and by UID may show as two "
        "companies." in mandates.notes
    )
    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_mandates_check_every_company_in_zefix_after_a_slow_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slow = expire_once_the_slow_read_is_alone(*watch_timeouts(monkeypatch))

    async with asyncio.timeout(10):
        result = await call("get_person_mandates", HANS_ARGS, handler=slow)

    mandates = contexts.PersonMandates.model_validate(result.structured_content)
    assert [note for note in mandates.notes if "unchecked" in note] == []
    assert [m.company.status for m in mandates.mandates] == ["active", "active", "deleted"]
    assert any("unread" in note for note in mandates.notes)


async def test_board_history_fails_plainly_when_zefix_does_not_answer_in_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("swiss_registry_mcp.contexts.persons.notices.MAX_SECONDS", 0.5)

    async def slow(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/firm/search.json"):
            await asyncio.sleep(30)
        return fake(request)

    start = time.perf_counter()
    result = await call("get_board_history", {"uid": HEAD_UID}, handler=slow)

    assert time.perf_counter() - start < 5
    assert error_text(result) == "Zefix did not answer in the time a call has"
    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_a_malformed_archive_pdf_fails_its_notice_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listed, content = ARCHIVE["1000005"]
    unknown_filter = content.replace(b"<< /Length", b"<< /Filter /Bogus /Length")
    monkeypatch.setitem(ARCHIVE, "1000005", (listed, unknown_filter))

    result = await call("find_persons", {"last_name": "Muster", "first_name": "Hans"})

    found = contexts.PersonCandidates.model_validate(result.structured_content)
    assert found.notices_read == 8
    assert "Notices that could not be fetched, so are missing: 1." in found.notes


async def test_an_unexpected_error_reading_a_notice_fails_that_notice_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing(text: str, language: NoticeLanguage | None) -> list[PersonEntry]:
        if "Example Gone AG" in text:
            raise ValueError("unexpected")
        return parse_person_entries(text, language)

    monkeypatch.setattr("swiss_registry_mcp.contexts.persons.notices.parse_person_entries", failing)

    result = await call("find_persons", {"last_name": "Muster", "first_name": "Hans"})

    found = contexts.PersonCandidates.model_validate(result.structured_content)
    assert found.notices_read == 8
    assert "Notices that could not be fetched, so are missing: 1." in found.notes


async def test_mandates_search_the_first_three_places_of_an_origin() -> None:
    searched: set[str] = set()

    def recording(request: httpx2.Request) -> httpx2.Response:
        if "keyword" in request.url.params:
            searched.add(request.url.params["keyword"])
        return fake(request)

    await call(
        "get_person_mandates",
        {"last_name": "Muster", "first_name": "Hans", "origin": "Adorf, Bdorf, Cdorf, Ddorf"},
        handler=recording,
    )

    assert {keyword.rsplit(" ", 1)[1] for keyword in searched if '" "' in keyword} == {
        '"Adorf"',
        '"Bdorf"',
        '"Cdorf"',
    }


def test_a_warning_list_names_five_people_and_counts_the_rest() -> None:
    given = ["Anton", "Bruno", "Carl", "Daniel", "Emil", "Felix", "Georg", "Hugo"]
    events = [entered(f"Hans {name}", residence="Bern", published="2020-01-01") for name in given]

    found, _ = within_lookback(candidates(events, "Muster", "Hans"), date(2010, 1, 1))

    assert {len(c.possible_conflation) for c in found} == {6}
    assert found[0].possible_conflation[5] == "And 2 more people."


@pytest.mark.parametrize(
    ("entry_id", "exit_id"), [("b", "c"), ("c", "b"), ("9", "10"), ("10", "9")]
)
def test_a_role_change_on_one_day_keeps_the_person_in_office_whatever_the_notice_ids(
    entry_id: str, exit_id: str
) -> None:
    joined = entered("Hans", residence="Bern", published="2005-01-01")
    same_day = date(2016, 3, 1)
    left, entered_again = (
        entered("Hans", residence="Bern", published="2016-03-01", left=left, notice_id=notice_id)
        for left, notice_id in ((True, exit_id), (False, entry_id))
    )

    periods = build_periods([joined, entered_again, left], None)

    assert [(p.from_date, p.to_date, p.ended_by) for p in periods] == [
        (date(2005, 1, 1), same_day, "exit_notice"),
        (same_day, None, None),
    ]


@pytest.mark.parametrize(
    ("name", "joins_the_group"),
    [("Hans Rudolf", True), ("Hans R.", True), ("Hans Robert", False)],
)
def test_an_unplaced_incomplete_notice_must_fit_every_name_of_the_group(
    name: str, joins_the_group: bool
) -> None:
    events = [
        placed(1, "2015-01-01", "Muster, Hans R.", origin="Adorf", residence="Bern"),
        placed(2, "2016-01-01", "Muster, Hans Rudolf", origin="Adorf", residence="Bern"),
        placed(3, "2019-01-01", f"Muster, {name}", origin="Adorf", residence=None),
    ]

    groups, unclaimed = people(events)

    assert [[e.notice_id for e in group] for group in groups] == [
        ["1", "2", "3"] if joins_the_group else ["1", "2"]
    ]
    assert [e.notice_id for e in unclaimed] == ([] if joins_the_group else ["3"])


@pytest.mark.parametrize(
    ("short_residence", "long_residence", "one_person"),
    [
        ("Neudorf (Bern)", "Bern", True),
        ("Adorf (Bern)", "Neudorf (Bern)", False),
        ("Bern", "Bern", True),
    ],
)
def test_a_shorter_given_name_links_across_spellings_of_one_place(
    short_residence: str, long_residence: str, one_person: bool
) -> None:
    events = [
        placed(1, "2015-01-01", "Muster, Hans", origin="Adorf", residence=short_residence),
        placed(2, "2016-01-01", "Muster, Hans", origin="Adorf", residence=short_residence),
        placed(3, "2015-06-01", "Muster, Hans Rudolf", origin="Adorf", residence=long_residence),
        placed(4, "2016-06-01", "Muster, Hans Rudolf", origin="Adorf", residence=long_residence),
    ]

    found = candidates(events, "Muster", "Hans")

    assert len(found) == (1 if one_person else 2)
    if one_person:
        assert f"residence {short_residence} 2015-2016" in found[0].joins[0]


def test_one_given_name_written_at_two_spellings_of_a_place_is_one_person() -> None:
    events = [
        placed(1, "2015-01-01", "Muster, Hans Rudolf", origin="Adorf", residence="Neudorf (Bern)"),
        placed(2, "2016-01-01", "Muster, Hans Rudolf", origin="Adorf", residence="Neudorf (Bern)"),
        placed(3, "2015-06-01", "Muster, Hans Rudolf", origin="Adorf", residence="Bern"),
        placed(4, "2016-06-01", "Muster, Hans Rudolf", origin="Adorf", residence="Bern"),
    ]

    assert len(candidates(events, "Muster", "Hans Rudolf")) == 1


CHID = "10203004005"
SINCE = date(2016, 12, 15)


def test_a_role_ended_under_the_uid_is_not_kept_open_by_the_ch_id_of_the_same_company() -> None:
    events = [
        entered(
            "Hans", residence="Bern", published="2005-03-01", chid=CHID, company_name="Beispiel AG"
        ),
        entered(
            "Hans",
            residence="Bern",
            published="2016-03-01",
            left=True,
            uid="000000001",
            company_name="Beispiel AG",
        ),
    ]

    found, hidden = within_lookback(candidates(events, "Muster", "Hans"), SINCE)

    assert (found, hidden) == ([], 1)


def test_a_ch_id_with_two_uids_of_its_name_stays_a_company_of_its_own() -> None:
    events = [
        entered(
            "Hans", residence="Bern", published="2005-03-01", chid=CHID, company_name="Beispiel AG"
        ),
        *(
            entered(
                "Hans",
                residence="Bern",
                published=published,
                left=left,
                uid=uid,
                company_name="Beispiel AG",
            )
            for uid, published, left in (
                ("000000001", "2014-01-01", False),
                ("000000001", "2016-03-01", True),
                ("000000002", "2013-01-01", False),
                ("000000002", "2015-03-01", True),
            )
        ),
    ]

    found, hidden = within_lookback(candidates(events, "Muster", "Hans"), SINCE)

    assert (len(found), hidden) == (1, 0)


def test_a_ch_id_whose_names_point_to_two_uids_stays_a_company_of_its_own() -> None:
    events = [
        entered(
            "Hans", residence="Bern", published="2005-03-01", chid=CHID, company_name="Beispiel AG"
        ),
        entered(
            "Hans",
            residence="Bern",
            published="2006-03-01",
            chid=CHID,
            company_name="Beispiel AG in Liquidation",
        ),
        entered(
            "Hans",
            residence="Bern",
            published="2016-03-01",
            left=True,
            uid="000000001",
            company_name="Beispiel AG",
        ),
        entered(
            "Hans",
            residence="Bern",
            published="2015-03-01",
            left=True,
            uid="000000002",
            company_name="Beispiel AG in Liquidation",
        ),
    ]

    found, hidden = within_lookback(candidates(events, "Muster", "Hans"), SINCE)

    assert (len(found), hidden) == (1, 0)


def test_a_company_renamed_keeps_one_entry_under_its_latest_name() -> None:
    events = [
        entered(
            "Hans", residence="Bern", published="2010-01-01", uid="000000001", company_name="Alt AG"
        ),
        entered(
            "Hans", residence="Bern", published="2018-01-01", uid="000000001", company_name="Neu AG"
        ),
    ]

    (found,) = candidates(events, "Muster", "Hans")

    assert [c.name for c in _summary(found).companies] == ["Neu AG"]


def test_two_companies_of_one_name_stay_two_entries() -> None:
    events = [
        entered("Hans", residence="Bern", published=published, uid=uid, company_name="Beispiel AG")
        for published, uid in (("2010-01-01", "000000001"), ("2012-01-01", "000000002"))
    ]

    (found,) = candidates(events, "Muster", "Hans")

    assert [c.name for c in _summary(found).companies] == ["Beispiel AG", "Beispiel AG"]


def unplaced(
    number: int, name: str, residence: str | None, *, published: str = "2019-01-01"
) -> PersonEvent:
    return placed(number, published, f"Muster, {name}", origin=None, residence=residence)


@pytest.mark.parametrize(
    ("name", "residence", "published", "joins_the_group"),
    [
        ("Hans", None, "2019-01-01", False),
        ("Hans", "Thun", "2019-01-01", False),
        ("Hans", "Bern", "2017-01-01", True),
        ("Hans", "Bern", "2019-01-01", False),
        ("Hans Rudolf", None, "2019-01-01", True),
        ("Hans Peter", None, "2019-01-01", False),
    ],
)
def test_an_unplaced_shorter_name_joins_only_at_a_residence_of_the_group_in_its_years(
    *, name: str, residence: str | None, published: str, joins_the_group: bool
) -> None:
    events = [
        placed(1, "2015-01-01", "Muster, Hans Rudolf", origin="Adorf", residence="Bern"),
        placed(2, "2016-01-01", "Muster, Hans Rudolf", origin="Adorf", residence="Bern"),
        unplaced(3, name, residence, published=published),
    ]

    groups, unclaimed = people(events)

    assert [e.notice_id for e in unclaimed] == ([] if joins_the_group else ["3"])
    assert [len(group) for group in groups] == [3 if joins_the_group else 2]


def test_an_unplaced_shorter_name_at_a_company_of_two_people_stays_unclaimed() -> None:
    elsewhere = "000000002"
    events = [
        entered("Hans Peter", residence="Zürich", published="2015-01-01", uid=elsewhere),
        entered("Hans Peter", residence="Zürich", published="2016-01-01", uid=elsewhere),
        placed(3, "2015-01-01", "Muster, Hans Rudolf", origin="Adorf", residence="Bern"),
        placed(4, "2016-01-01", "Muster, Hans Rudolf", origin="Adorf", residence="Bern"),
        unplaced(5, "Hans", None),
    ]

    groups, unclaimed = people(events)

    assert sorted(len(group) for group in groups) == [2, 2]
    assert [e.notice_id for e in unclaimed] == ["5"]


def test_a_residence_that_shares_a_company_with_two_people_stays_apart() -> None:
    company, elsewhere = "000000001", "000000003"
    events = [
        entered("Hans", residence="Bern", published="2013-01-01", uid=company),
        entered("Hans", residence="Bern", published="2016-01-01", uid=company),
        entered("Hans", residence="Zürich", published="2013-02-01", uid=elsewhere),
        entered("Hans", residence="Zürich", published="2016-02-01", uid=company),
        entered("Hans", residence="Thun", published="2014-06-01", uid=company),
    ]

    groups, _ = people(events)

    assert sorted(sorted({e.entry.residence or "" for e in group}) for group in groups) == [
        ["Bern"],
        ["Thun"],
        ["Zürich"],
    ]


def notice_of(entries: list[PersonEvent], text: str) -> ReadNotice:
    return ReadNotice(
        id="N1",
        published=date(2019, 5, 1),
        company=LiveCompany(uid="000000001", name="Example AG"),
        text=text,
        events=entries,
    )


PROSE_TWO_PEOPLE = (
    "Muster, Hans Peter, von Adorf, in Bern, Mitglied. Muster, Hans Rudolf, de Adorf, à Bern, "
    "est nommé administrateur avec signature collective à deux."
)


def test_a_parsed_person_with_other_given_names_does_not_hide_an_unparsed_passage() -> None:
    parsed = entered("Hans Peter", residence="Bern", published="2019-05-01")

    passages = unparsed_passages([notice_of([parsed], PROSE_TWO_PEOPLE)], "Muster", "Hans Rudolf")

    assert ["Muster, Hans Rudolf" in p.text for p in passages] == [True]


def test_a_notice_naming_only_another_given_name_gives_no_passage() -> None:
    text = "Muster, Hans Peter, von Adorf, in Bern, Mitglied."
    parsed = entered("Hans Peter", residence="Bern", published="2019-05-01")

    assert unparsed_passages([notice_of([parsed], text)], "Muster", "Hans Rudolf") == []
    assert unparsed_passages([notice_of([], text)], "Muster", "Hans Rudolf") == []


def test_a_single_given_name_finds_every_passage_that_starts_with_it() -> None:
    passages = unparsed_passages([notice_of([], PROSE_TWO_PEOPLE)], "Muster", "Hans")

    assert len(passages) == 1
    assert passages[0].text.startswith("Muster, Hans Peter")


def test_a_parsed_short_name_hides_the_passage_of_the_longer_name_asked_for() -> None:
    # names_fit takes a short entry for the longer name, as the identity rules do.
    parsed = entered("Hans", residence="Bern", published="2019-05-01")

    passages = unparsed_passages([notice_of([parsed], PROSE_TWO_PEOPLE)], "Muster", "Hans Rudolf")

    assert passages == []


def zefix_stub(**methods: object) -> Upstream:
    return cast(Upstream, cast(object, SimpleNamespace(zefix=SimpleNamespace(**methods))))


BRANCH = FirmRef(
    name="Zweigniederlassung Beispiel AG",
    ehraid=7,
    uid="CHE111222333",
    legal_form_id=9,
    delete_date=date(2016, 6, 30),
)


@pytest.mark.parametrize("budgeted", [True, False])
async def test_a_branch_whose_head_office_is_not_known_does_not_close_the_roles(
    budgeted: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def branch_row(*_: object) -> FirmRef:
        return BRANCH

    monkeypatch.setattr(PERSON_MANDATES, "_firm_row", branch_row)
    joined = entered("Hans", residence="Bern", published="2010-01-01")
    get_firm = AsyncMock(side_effect=UpstreamError("down"))
    upstream = zefix_stub(get_firm=get_firm)
    with Budget() as budget:
        if not budgeted:
            budget.used = budget.limit - 1
        firms = await _firms(upstream, ["000000001"], budget)
        notes = _firm_notes(firms, budget)
        mandate = _mandate([joined], firms.found.get("000000001"))

    assert (firms.found, firms.failed, firms.unchecked) == ({}, int(budgeted), int(not budgeted))
    assert len(notes) == 1
    assert ("failed" if budgeted else "unchecked") in notes[0]
    assert [(p.to_date, p.ended_by) for p in mandate.periods] == [(None, None)]
    assert get_firm.await_count == int(budgeted)


@pytest.mark.parametrize("budgeted", [True, False])
async def test_a_branch_s_head_office_deleted_by_a_seat_move_does_not_close_the_roles(
    budgeted: bool,
) -> None:
    branch = FirmRef(
        name="Beispiel AG, Zweigniederlassung", ehraid=5, uid="CHE111222333", legal_form_id=9
    )
    old = FirmRef(
        name="Beispiel AG",
        ehraid=6,
        uid="CHE000000001",
        status="GELOESCHT",
        delete_date=date(2019, 6, 30),
    )
    live = FirmRef(name="Beispiel AG", ehraid=7, uid="CHE000000001", status="EXISTIEREND")

    async def search_firms(query: SearchQuery) -> SearchPage:
        return SearchPage(firms=[branch] if "111" in (query.name or "") else [old, live])

    search = AsyncMock(side_effect=search_firms)
    get_firm = AsyncMock(return_value=SimpleNamespace(main_offices=[old]))
    upstream = zefix_stub(search_firms=search, get_firm=get_firm)
    joined = entered("Hans", residence="Bern", published="2015-01-01", uid="111222333")
    with Budget() as budget:
        if not budgeted:
            budget.used = budget.limit - 2
        firms = await _firms(upstream, ["111222333"], budget)
        [mandate] = _mandates([joined], firms.found)

    assert [(p.to_date, p.ended_by) for p in mandate.periods] == [(None, None)]
    assert (mandate.company.status, firms.unchecked) == (("active", 0) if budgeted else (None, 1))
    assert search.await_count == 1 + budgeted


def test_a_company_s_deletion_holds_when_only_its_ch_id_lookup_found_it() -> None:
    by_uid = entered("Hans", residence="Bern", published="2010-01-01", uid="111222333")
    by_chid = entered(
        "Hans",
        residence="Bern",
        published="2005-01-01",
        chid="02030000001",
        company_name="Beispiel AG",
    )
    firm = FirmRef(name="Beispiel AG", ehraid=8, uid="CHE111222333", delete_date=date(2016, 6, 30))

    [mandate] = _mandates([by_uid, by_chid], {"02030000001": firm})

    assert (mandate.company.name, mandate.deleted_on) == ("Beispiel AG", date(2016, 6, 30))


def test_a_ch_id_zefix_did_not_find_folds_into_its_uid_s_mandate_by_name() -> None:
    by_chid = entered(
        "Hans", residence="Bern", published="2005-03-01", chid=CHID, company_name="Beispiel AG"
    )
    by_uid = entered(
        "Hans",
        residence="Bern",
        published="2016-03-01",
        left=True,
        uid="000000001",
        company_name="Beispiel AG",
    )
    firm = FirmRef(name="Beispiel AG", ehraid=8, uid="CHE000000001", delete_date=date(2017, 6, 30))

    for found in ({}, {"000000001": firm}):
        [mandate] = _mandates([by_chid, by_uid], found)

        assert [(p.from_date, p.to_date) for p in mandate.periods] == [
            (date(2005, 3, 1), date(2016, 3, 1))
        ]
        assert mandate.deleted_on == (firm.delete_date if found else None)


@pytest.mark.parametrize(
    ("chid_row", "uid_row", "ended"),
    [
        (
            FirmRef(name="Beispiel AG", ehraid=8, uid="CHE000000001"),
            FirmRef(
                name="Beispiel AG", ehraid=9, uid="CHE000000001", delete_date=date(2020, 6, 30)
            ),
            [(date(2005, 3, 1), date(2020, 6, 30), "company_deletion")],
        ),
        (
            FirmRef(
                name="Beispiel AG",
                ehraid=8,
                uid="CHE000000001",
                status="GELOESCHT",
                delete_date=date(2010, 6, 30),
            ),
            FirmRef(name="Beispiel SA", ehraid=9, uid="CHE000000001", status="EXISTIEREND"),
            [(date(2005, 3, 1), None, None)],
        ),
    ],
)
def test_a_uid_s_deletion_comes_from_any_of_its_rows_unless_a_seat_still_exists(
    chid_row: FirmRef,
    uid_row: FirmRef,
    ended: list[tuple[date, date | None, str | None]],
) -> None:
    old = entered(
        "Hans", residence="Bern", published="2005-03-01", chid=CHID, company_name="Beispiel AG"
    )
    new = entered(
        "Hans",
        residence="Bern",
        published="2019-03-01",
        uid="000000001",
        company_name="Beispiel AG",
    )

    for events in ([old, new], [new, old]):
        [mandate] = _mandates(events, {CHID: chid_row, "000000001": uid_row})

        assert [(p.from_date, p.to_date, p.ended_by) for p in mandate.periods] == ended


@pytest.mark.parametrize("budgeted", [True, False])
async def test_a_live_sibling_seat_decides_a_deleted_ch_id_seat_s_closure(budgeted: bool) -> None:
    old = FirmRef(
        name="Beispiel AG",
        ehraid=8,
        uid="CHE000000001",
        chid=f"CH{CHID}",
        status="GELOESCHT",
        delete_date=date(2010, 6, 30),
    )
    live = FirmRef(name="Beispiel SA", ehraid=9, uid="CHE000000001", status="EXISTIEREND")

    async def search_firms(query: SearchQuery) -> SearchPage:
        return SearchPage(firms=[old, live] if (query.name or "").startswith("CHE") else [old])

    search = AsyncMock(side_effect=search_firms)
    upstream = zefix_stub(search_firms=search)
    joined = entered(
        "Hans", residence="Bern", published="2005-03-01", chid=CHID, company_name="Beispiel AG"
    )
    with Budget() as budget:
        if not budgeted:
            budget.used = budget.limit - 1
        firms = await _firms(upstream, [CHID], budget)
        notes = _firm_notes(firms, budget)
        [mandate] = _mandates([joined], firms.found)

    assert [(p.to_date, p.ended_by) for p in mandate.periods] == [(None, None)]
    assert (mandate.company.name, firms.unchecked) == (
        ("Beispiel SA", 0) if budgeted else ("Beispiel AG", 1)
    )
    assert [n for n in notes if "unchecked" in n] == ([] if budgeted else notes)
    assert search.await_count == 1 + budgeted


async def test_a_seat_list_zefix_cuts_short_leaves_a_deleted_ch_id_seat_unchecked() -> None:
    old = FirmRef(
        name="Beispiel AG",
        ehraid=8,
        uid="CHE000000001",
        chid=f"CH{CHID}",
        status="GELOESCHT",
        delete_date=date(2010, 6, 30),
    )

    async def search_firms(query: SearchQuery) -> SearchPage:
        cut = (query.name or "").startswith("CHE")
        return SearchPage(firms=[old], has_more_results=cut)

    upstream = zefix_stub(search_firms=search_firms)
    joined = entered(
        "Hans", residence="Bern", published="2005-03-01", chid=CHID, company_name="Beispiel AG"
    )
    with Budget() as budget:
        firms = await _firms(upstream, [CHID], budget)
        notes = _firm_notes(firms, budget)
        [mandate] = _mandates([joined], firms.found)

    assert [(p.to_date, p.ended_by) for p in mandate.periods] == [(None, None)]
    assert firms.unchecked == 1
    assert [n for n in notes if "unchecked" in n] == notes


async def test_board_history_applies_no_deletion_from_a_seat_list_zefix_cuts_short(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for seat in (HEAD, OTHER_SEAT):
        monkeypatch.setitem(seat, "status", "GELOESCHT")
        monkeypatch.setitem(seat, "deleteDate", "2011-01-01")

    def cut_short(request: httpx2.Request) -> httpx2.Response:
        response = fake(request)
        if request.url.path.endswith("/firm/search.json"):
            return httpx2.Response(200, json={**response.json(), "hasMoreResults": True})
        return response

    result = await call("get_board_history", {"uid": HEAD_UID}, handler=cut_short)

    history = contexts.BoardHistory.model_validate(result.structured_content)
    ended = [p.ended_by for h in history.holders for p in h.periods]
    assert (history.deleted_on, "company_deletion" in ended) == (None, False)
    assert SEATS_CUT_SHORT_NOTE in history.notes


@pytest.mark.parametrize("cut_short", [False, True])
async def test_a_live_seat_decides_a_uid_s_closure_whatever_its_search_row(
    cut_short: bool,
) -> None:
    old = FirmRef(
        name="Beispiel AG",
        ehraid=8,
        uid="CHE000000001",
        status="GELOESCHT",
        delete_date=date(2010, 6, 30),
    )
    live = FirmRef(name="Beispiel SA", ehraid=9, uid="CHE000000001", status="EXISTIEREND")

    page = SearchPage(firms=[old] if cut_short else [old, live], has_more_results=cut_short)
    search_firms = AsyncMock(return_value=page)
    upstream = zefix_stub(search_firms=search_firms)
    joined = entered("Hans", residence="Bern", published="2005-03-01")
    with Budget() as budget:
        firms = await _firms(upstream, ["000000001"], budget)
        [mandate] = _mandates([joined], firms.found)

    assert [(p.to_date, p.ended_by) for p in mandate.periods] == [(None, None)]
    assert (mandate.company.name, firms.unchecked) == (
        ("Example AG", 1) if cut_short else ("Beispiel SA", 0)
    )


def test_a_warning_names_only_people_kept_as_candidates() -> None:
    events = [
        entered("Hans Peter", residence="Bern", published="2020-01-01"),
        entered("Hans Peter", residence="Bern", published="2022-01-01"),
        entered("Hans", residence="Basel", published="2004-01-01", uid="000000003"),
    ]

    [found] = candidates(events, "Muster", "Hans Peter")
    both = candidates(events, "Muster", "Hans")

    assert (found.possible_conflation, found.possible_split) == ([], [])
    assert [c.possible_split for c in both] == [
        ["Hans, of Adorf, in Basel 2004-2004"],
        ["Hans Peter, of Adorf, in Bern 2020-2022"],
    ]


def test_a_residence_without_diacritics_picks_the_person_whose_notices_write_them() -> None:
    found = candidates(
        [
            entered("Hans", residence="Zürich", published="2020-01-01", uid="111111111"),
            entered("Hans", residence="Zürich", published="2021-01-01", uid="111111111"),
            entered("Hans", residence="Bdorf", published="2020-01-01", uid="222222222"),
            entered("Hans", residence="Bdorf", published="2021-01-01", uid="333333333"),
        ],
        "Muster",
        "Hans",
    )

    chosen = _choose(found, "Hans Muster", origin="Adorf", residence="Zurich", unread=0)

    assert [place.place for place in chosen.residences] == ["Zürich"]


@pytest.mark.parametrize(
    ("residence", "picked"),
    [
        ("Bdorf (Cdorf)", "Bdorf"),
        ("Edorf (Cdorf)", None),
        ("Nuerensdorf", "Birchwil (Nuerensdorf)"),
        ("  ", None),
    ],
)
def test_a_residence_picks_the_person_whose_notices_write_the_same_place(
    residence: str, picked: str | None
) -> None:
    found = candidates(
        [
            entered("Hans Peter", residence="Bdorf", published="2010-01-01"),
            entered("Hans Rudolf", residence="Adorf (Cdorf)", published="2010-01-01", uid="2"),
            entered("Hans Ulrich", residence="Birchwil (Nuerensdorf)", published="2010-01-01"),
        ],
        "Muster",
        "Hans",
    )

    if picked is None:
        with pytest.raises(PersonNotFoundError, match="^3 people named Hans Muster"):
            _choose(found, "Hans Muster", origin="Adorf", residence=residence, unread=0)
    else:
        chosen = _choose(found, "Hans Muster", origin="Adorf", residence=residence, unread=0)
        assert [place.place for place in chosen.residences] == [picked]


async def test_mandates_refuse_a_blank_residence() -> None:
    result = await call(
        "get_person_mandates",
        {"last_name": "Muster", "first_name": "Hans", "origin": "Musterdorf", "residence": "  "},
    )

    assert "residence\n  String should have at least 1 character" in error_text(result)


def test_a_residence_another_candidate_also_lives_in_is_not_offered_as_a_hint() -> None:
    found = candidates(
        [
            entered("Hans Peter", residence="Bern", published="2010-01-01"),
            entered("Hans Rudolf", residence="Ort (Bern)", published="2010-01-01", uid="000000002"),
        ],
        "Muster",
        "Hans",
    )

    with pytest.raises(PersonNotFoundError) as error:
        _choose(found, "Hans Muster", origin="Adorf", residence=None, unread=0)

    assert str(error.value).split(" 1. ")[1] == (
        'Hans Peter, of Adorf, in Bern 2010-2010, 1 notices: pass first_name "Hans Peter". 2. '
        'Hans Rudolf, of Adorf, in Ort (Bern) 2010-2010, 1 notices: pass first_name "Hans '
        'Rudolf".'
    )
