import asyncio
from datetime import date
import json
import logging
import re
import time
from uuid import UUID

import httpx2
import pytest

from swiss_registry_mcp.upstream import Notice
from swiss_registry_mcp.upstream import open_upstream
from swiss_registry_mcp.upstream import PublicationPage
from swiss_registry_mcp.upstream import SearchQuery
from swiss_registry_mcp.upstream import UpstreamError
from swiss_registry_mcp.upstream import UpstreamSettings
from swiss_registry_mcp.upstream import USER_AGENT
from tests.offline_server import fake_upstream_settings
from tests.offline_server import NOTICE_ID
from tests.offline_server import NOTICE_TEXT
from tests.offline_server import NOTICE_XML
from tests.offline_server import pdf_of
from tests.offline_server import PUBLICATIONS

FIRM = {"name": "Example AG", "ehraid": 1}
QUERY = SearchQuery(
    name="Example",
    active_only=True,
    language_key="en",
    max_entries=5,
    legal_forms=None,
    registry_offices=None,
)


class Answers:
    """Answers each request with the next response, and keeps every request it got."""

    def __init__(self, *responses: httpx2.Response) -> None:
        self.responses: list[httpx2.Response] = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.responses.pop(0)


def status(code: int, headers: dict[str, str] | None = None) -> httpx2.Response:
    return httpx2.Response(code, headers=headers, json={"error": "internal detail"})


async def test_sends_the_search_with_zefix_names_and_an_honest_user_agent(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(httpx2.Response(200, json={"list": [FIRM], "hasMoreResults": True}))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        page = await upstream.zefix.search_firms(QUERY)

    sent = answers.requests[0]
    assert json.loads(sent.content) == {
        "name": "Example",
        "activeOnly": True,
        "languageKey": "en",
        "maxEntries": 5,
    }
    assert sent.headers["User-Agent"] == USER_AGENT
    assert re.fullmatch(r"[a-z-]+/\d+\.\d+\.\d+", USER_AGENT)
    assert [firm.name for firm in page.firms] == ["Example AG"]
    assert page.has_more_results


async def test_a_search_without_results_is_empty(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(httpx2.Response(404, json={"error": {"code": "API.ZFR.SEARCH.NORESULT"}}))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        page = await upstream.zefix.search_firms(QUERY)

    assert page.firms == []


async def test_an_unknown_firm_is_none(upstream_settings: UpstreamSettings) -> None:
    async with open_upstream(
        upstream_settings, httpx2.MockTransport(Answers(status(404)))
    ) as upstream:
        assert await upstream.zefix.get_firm(7) is None


async def test_reads_a_detail_with_only_its_name_and_id_and_ignores_unknown_fields(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(httpx2.Response(200, json={**FIRM, "somethingNew": [1, 2]}))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        firm = await upstream.zefix.get_firm(1)

    assert firm is not None
    assert (firm.name, firm.branch_offices, firm.address) == ("Example AG", None, None)
    assert answers.requests[0].url == "https://zefix.example.com/api/v1/firm/1/withoutShabPub.json"


@pytest.mark.parametrize(
    ("answer", "message"), [(403, "403 Forbidden"), (500, "500 Internal Server Error")]
)
async def test_an_error_status_names_it_without_the_body(
    upstream_settings: UpstreamSettings,
    caplog: pytest.LogCaptureFixture,
    *,
    answer: int,
    message: str,
) -> None:
    async with open_upstream(
        upstream_settings, httpx2.MockTransport(Answers(status(answer)))
    ) as upstream:
        with pytest.raises(UpstreamError) as error:
            await upstream.zefix.get_firm(1)

    expected = f"{message} for GET https://zefix.example.com/api/v1/firm/1/withoutShabPub.json"
    assert str(error.value) == expected
    assert "internal detail" not in caplog.text
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].getMessage() == "Upstream request returned an error status"
    assert warnings[0].exc_info is None


async def test_an_http_error_names_the_type_method_and_url_without_query(
    upstream_settings: UpstreamSettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def failing(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("")

    with caplog.at_level(logging.WARNING):
        async with open_upstream(upstream_settings, httpx2.MockTransport(failing)) as upstream:
            with pytest.raises(UpstreamError) as error:
                await upstream.shab.list_publications(uid="CHE-000.000.000", page=0, size=1)

    assert str(error.value) == "ReadTimeout for GET https://shab.example.com/api/v1/publications"
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].getMessage() == "Upstream request failed"
    assert warnings[0].exc_info is not None


async def test_retries_a_read_until_it_succeeds(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(status(429), status(503), httpx2.Response(200, json=FIRM))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        firm = await upstream.zefix.get_firm(1)

    assert firm is not None
    assert len(answers.requests) == 3


async def test_gives_up_after_the_last_attempt(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(status(503), status(503), status(503))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        with pytest.raises(UpstreamError, match="503 Service Unavailable"):
            await upstream.zefix.get_firm(1)
    assert len(answers.requests) == 3


async def test_does_not_wait_longer_than_the_retry_settings_allow(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(status(429, headers={"Retry-After": "3600"}))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        with pytest.raises(UpstreamError, match="429"):
            await upstream.zefix.get_firm(1)
    assert len(answers.requests) == 1


async def test_waits_as_long_as_retry_after_asks_within_the_limit() -> None:
    answers = Answers(status(429, headers={"Retry-After": "0.2"}), httpx2.Response(200, json=FIRM))
    settings = fake_upstream_settings(max_wait_seconds=1)

    started = time.monotonic()
    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstream:
        firm = await upstream.zefix.get_firm(1)

    assert firm is not None
    assert len(answers.requests) == 2
    assert time.monotonic() - started >= 0.2  # noqa: PLR2004 - the Retry-After above


async def test_gives_up_on_a_request_past_the_total_deadline() -> None:
    async def slow(_: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(5)
        return httpx2.Response(200, json=FIRM)

    settings = fake_upstream_settings(total_timeout_seconds=0.1)
    started = time.monotonic()
    async with open_upstream(settings, httpx2.MockTransport(slow)) as upstream:
        with pytest.raises(UpstreamError) as error:
            await upstream.shab.list_publications(uid="CHE-000.000.000", page=0, size=1)

    assert str(error.value) == (
        "GET https://shab.example.com/api/v1/publications took longer than 0.1 s"
    )
    assert time.monotonic() - started < 1


async def test_gives_up_on_the_legal_forms_past_the_deadline() -> None:
    async def slow(_: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(5)
        return httpx2.Response(200, json=[])

    settings = fake_upstream_settings(total_timeout_seconds=0.1)
    async with open_upstream(settings, httpx2.MockTransport(slow)) as upstream:
        results = await asyncio.gather(
            upstream.zefix.legal_forms(), upstream.zefix.legal_forms(), return_exceptions=True
        )

    assert [str(result) for result in results] == [
        "Zefix did not list the legal forms in 0.1 s"
    ] * 2


async def test_retries_a_search_on_a_rate_limit_only(upstream_settings: UpstreamSettings) -> None:
    """The search is a POST, which `RetryAfterPolicy` sends again on a 429 but not on a 503."""
    rate_limited = Answers(status(429), httpx2.Response(200, json={"list": [FIRM]}))
    unavailable = Answers(status(503))

    async with open_upstream(upstream_settings, httpx2.MockTransport(rate_limited)) as upstream:
        assert len((await upstream.zefix.search_firms(QUERY)).firms) == 1
    async with open_upstream(upstream_settings, httpx2.MockTransport(unavailable)) as upstream:
        with pytest.raises(UpstreamError, match="503"):
            await upstream.zefix.search_firms(QUERY)

    assert (len(rate_limited.requests), len(unavailable.requests)) == (2, 1)


async def test_does_not_follow_a_redirect(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(httpx2.Response(302, headers={"Location": "https://elsewhere.example.com/"}))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        with pytest.raises(UpstreamError, match="302 Found"):
            await upstream.zefix.get_firm(1)
    assert [request.url.host for request in answers.requests] == ["zefix.example.com"]


async def test_refuses_a_body_past_the_size_limit(upstream_settings: UpstreamSettings) -> None:
    huge = httpx2.Response(200, content=b'{"name": "' + b"x" * (3 * 1024 * 1024) + b'"}')

    async with open_upstream(upstream_settings, httpx2.MockTransport(Answers(huge))) as upstream:
        with pytest.raises(UpstreamError, match="more than 2097152 bytes"):
            await upstream.zefix.get_firm(1)


async def test_a_body_that_does_not_fit_the_model_is_an_upstream_error(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(httpx2.Response(200, json={"name": "Example AG"}))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        with pytest.raises(UpstreamError, match="Unexpected response: ehraid: Field required"):
            await upstream.zefix.get_firm(1)


async def test_fetches_the_legal_forms_once(upstream_settings: UpstreamSettings) -> None:
    forms = [{"id": 3, "name": {"de": "Aktiengesellschaft"}}]
    answers = Answers(httpx2.Response(200, json=forms))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        first = await upstream.zefix.legal_forms()
        async with upstream.zefix._legal_forms_lock:
            second = await upstream.zefix.legal_forms()

    assert first == second
    assert len(answers.requests) == 1


async def test_concurrent_cold_legal_form_callers_fetch_once(
    upstream_settings: UpstreamSettings,
) -> None:
    forms = [{"id": 3, "name": {"de": "Aktiengesellschaft"}}]
    requests: list[httpx2.Request] = []

    async def slow_forms(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        await asyncio.sleep(0.01)
        return httpx2.Response(200, json=forms)

    async with open_upstream(upstream_settings, httpx2.MockTransport(slow_forms)) as upstream:
        first, second = await asyncio.gather(
            upstream.zefix.legal_forms(), upstream.zefix.legal_forms()
        )

    assert first == second
    assert len(requests) == 1
    assert (requests[0].method, requests[0].url.path) == ("GET", "/api/v1/legalForm")


async def test_a_404_on_legal_forms_is_an_upstream_error(
    upstream_settings: UpstreamSettings,
) -> None:
    async with open_upstream(
        upstream_settings, httpx2.MockTransport(Answers(status(404)))
    ) as upstream:
        with pytest.raises(UpstreamError) as error:
            await upstream.zefix.legal_forms()

    assert str(error.value) == "Zefix lists no legal forms"


async def test_does_not_keep_a_failed_legal_form_fetch(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(status(500), httpx2.Response(200, json=[]))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        with pytest.raises(UpstreamError):
            await upstream.zefix.legal_forms()
        assert await upstream.zefix.legal_forms() == []


HOSTILE_XML = b"""<?xml version="1.0"?>
<!DOCTYPE publication [<!ENTITY secret SYSTEM "file:///etc/passwd">]>
<publication><content><publicationText>&secret;</publicationText></content></publication>"""


def page_of_publications() -> httpx2.Response:
    return httpx2.Response(200, json={"content": PUBLICATIONS, "total": 3})


async def list_page(
    settings: UpstreamSettings,
    answers: Answers,
    uid: str = "CHE000000000",
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    sub_rubric: str | None = None,
) -> PublicationPage:
    async with open_upstream(settings, httpx2.MockTransport(answers)) as upstream:
        return await upstream.shab.list_publications(
            uid=uid,
            page=1,
            size=5,
            date_from=date_from,
            date_to=date_to,
            sub_rubric=sub_rubric,
        )


async def get_notice(settings: UpstreamSettings, body: bytes) -> Notice:
    transport = httpx2.MockTransport(Answers(httpx2.Response(200, content=body)))
    async with open_upstream(settings, transport) as upstream:
        notice = await upstream.shab.get_notice(UUID(NOTICE_ID))
    assert notice is not None
    return notice


async def test_lists_published_notices_by_formatted_uid_newest_first(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(page_of_publications())

    page = await list_page(upstream_settings, answers)

    assert page.total == 3
    assert dict(answers.requests[0].url.params) == {
        "publicationStates": "PUBLISHED",
        "tenant": "shab",
        "uids": "CHE-000.000.000",
        "pageRequest.page": "1",
        "pageRequest.size": "5",
        "pageRequest.sortOrders": "column:PUBLICATION_DATE|direction:DESC",
    }


async def test_sends_the_publication_filters_it_is_given(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(page_of_publications())

    await list_page(
        upstream_settings,
        answers,
        "che 000.000.000",
        date_from=date(2025, 1, 1),
        date_to=date(2025, 12, 31),
        sub_rubric="HR02",
    )

    params = answers.requests[0].url.params
    assert params["uids"] == "CHE-000.000.000"
    assert (params["publicationDate.start"], params["publicationDate.end"]) == (
        "2025-01-01",
        "2025-12-31",
    )
    assert params["subRubrics"] == "HR02"


async def test_retries_an_unavailable_shab(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(status(503), page_of_publications())

    assert (await list_page(upstream_settings, answers)).total == 3
    assert len(answers.requests) == 2


async def test_a_shab_error_status_is_an_upstream_error_without_its_query(
    upstream_settings: UpstreamSettings,
) -> None:
    with pytest.raises(UpstreamError) as error:
        await list_page(upstream_settings, Answers(status(404)))

    assert str(error.value) == "404 Not Found for GET https://shab.example.com/api/v1/publications"


async def test_a_list_that_does_not_fit_the_model_is_an_upstream_error(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(httpx2.Response(200, json={"content": []}))

    with pytest.raises(UpstreamError, match="Unexpected response: total: Field required"):
        await list_page(upstream_settings, answers)


async def test_parses_a_notice(upstream_settings: UpstreamSettings) -> None:
    notice = await get_notice(upstream_settings, NOTICE_XML)

    assert notice.publication_text == NOTICE_TEXT
    assert (notice.journal_number, str(notice.journal_date)) == ("1234", "2026-01-05")
    assert (notice.capital_nominal, notice.capital_paid) == ("100000.00", "50000.00")
    assert (notice.company_uid, notice.company_name) == ("123456789", "Example AG")
    assert notice.language == "de"


@pytest.mark.parametrize(
    "body",
    [
        b"<p><meta><language>en</language></meta><content/></p>",
        b"<p><content><commonsNew><company><uid>CHE-1</uid></company></commonsNew></content></p>",
    ],
    ids=["unknown-language", "malformed-uid"],
)
async def test_a_notice_without_a_readable_company_or_language_leaves_them_null(
    upstream_settings: UpstreamSettings, body: bytes
) -> None:
    notice = await get_notice(upstream_settings, body)

    assert (notice.company_uid, notice.company_name, notice.language) == (None, None, None)


async def test_lists_the_values_of_a_notice_without_text(
    upstream_settings: UpstreamSettings,
) -> None:
    body = b"<SB01:publication xmlns:SB01='x'><content><debtor><name>Example AG</name></debtor>"
    body += b"<orderNo>42</orderNo></content></SB01:publication>"

    notice = await get_notice(upstream_settings, body)

    assert notice.publication_text is None
    assert notice.fields == [("debtor/name", "Example AG"), ("orderNo", "42")]


@pytest.mark.parametrize(
    ("body", "problem"),
    [
        (HOSTILE_XML, "EntitiesForbidden"),
        (b"<publication><content>", "ParseError"),
        (b"<publication><meta/></publication>", "the notice has no content"),
    ],
)
async def test_a_notice_that_does_not_parse_is_an_upstream_error(
    upstream_settings: UpstreamSettings, body: bytes, problem: str
) -> None:
    with pytest.raises(UpstreamError, match=problem):
        await get_notice(upstream_settings, body)


async def test_a_bad_journal_date_is_not_repeated_in_the_error(
    upstream_settings: UpstreamSettings,
) -> None:
    body = b"<p><content><journalDate>Example text</journalDate></content></p>"

    with pytest.raises(UpstreamError) as error:
        await get_notice(upstream_settings, body)

    assert str(error.value) == "Unexpected response: journalDate is not a date"


@pytest.mark.parametrize("branching", [b"", b"<b/>"], ids=["chain", "with-siblings"])
async def test_a_notice_nested_past_the_limit_is_refused(
    upstream_settings: UpstreamSettings, branching: bytes
) -> None:
    depth = 20_000
    body = b"<p><content>" + (b"<a>" + branching) * depth + b"<c>t</c>" + b"</a>" * depth
    body += b"</content></p>"

    with pytest.raises(UpstreamError, match="nests too deeply"):
        await get_notice(upstream_settings, body)


async def test_a_notice_with_far_more_text_than_a_notice_holds_is_refused(
    upstream_settings: UpstreamSettings,
) -> None:
    path = b"<level>" * 20
    body = b"<p><content>" + path + b"<z>t</z>" * 30_000 + b"</level>" * 20 + b"</content></p>"

    with pytest.raises(UpstreamError, match="holds too much"):
        await get_notice(upstream_settings, body)


async def test_reads_a_notice_nested_as_deep_as_real_ones_are(
    upstream_settings: UpstreamSettings,
) -> None:
    depth = 20
    body = b"<p><content>" + b"<a>" * depth + b"x" + b"</a>" * depth + b"</content></p>"

    notice = await get_notice(upstream_settings, body)

    assert notice.fields == [("/".join(["a"] * depth), "x")]


async def test_keeps_mixed_content_text_in_a_notice_without_publication_text(
    upstream_settings: UpstreamSettings,
) -> None:
    body = b"<p><content><a>hello<b>world</b></a></content></p>"

    notice = await get_notice(upstream_settings, body)

    assert notice.fields == [("a", "hello"), ("a/b", "world")]


async def test_a_notice_with_text_lists_no_values(upstream_settings: UpstreamSettings) -> None:
    assert (await get_notice(upstream_settings, NOTICE_XML)).fields == []


async def test_searches_the_archive_by_keyword_and_reads_a_suffixed_id(
    upstream_settings: UpstreamSettings,
) -> None:
    row = {
        "id": "4000001_conflict",
        "heading": "hr",
        "title": "Example AG, Bern",
        "publicationTime": "2008-04-25T00:00:00.000Z",
    }
    answers = Answers(httpx2.Response(200, json={"content": [row], "total": 1}))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        page = await upstream.shab_archive.search(
            '"Muster, Hans"', page=2, size=50, date_to=date(2010, 1, 31)
        )

    assert dict(answers.requests[0].url.params) == {
        "tenant": "shab",
        "keyword": '"Muster, Hans"',
        "pageRequest.page": "2",
        "pageRequest.size": "50",
        "publicationDate.end": "2010-01-31",
    }
    assert [(found.id, found.publication_time.year) for found in page.content] == [
        ("4000001_conflict", 2008)
    ]


@pytest.mark.parametrize(
    ("closing", "register_id"),
    [
        ("Tagebuch Nr. 9 vom 25.03.2003 (00000042 / CH-020.3.000.000-0)", "02030000000"),
        ("Tagesregister-Nr. 9 vom 19.08.2014 / CHE-000.000.000 / 00000042", "000000000"),
        ("Tagesregister-Nr. 9 / CHE-000.000.000 / 00000043", None),
    ],
)
async def test_reads_an_archive_notice_and_the_company_its_closing_line_names(
    upstream_settings: UpstreamSettings, closing: str, register_id: str | None
) -> None:
    pdf = pdf_of(
        "Example AG, in Zihlschlacht-",
        "Sitterdorf. Eingetragene Personen: Muster, Hans, Mitglied des Verwaltungs-",
        "rates.",
        closing,
    )
    answers = Answers(httpx2.Response(200, content=pdf))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        notice = await upstream.shab_archive.get_notice("42")

    assert answers.requests[0].url.path == "/api/v1/archive/42/pdf"
    assert notice is not None
    assert notice.text.startswith(
        "Example AG, in Zihlschlacht-Sitterdorf. Eingetragene Personen: Muster, Hans, Mitglied "
        "des Verwaltungsrates."
    )
    assert notice.register_id == register_id


async def test_keeps_only_the_notice_of_a_shared_pdf_whose_closing_line_names_the_id(
    upstream_settings: UpstreamSettings,
) -> None:
    pdf = pdf_of(
        "Example Other AG, in Bern. Eingetragene Personen: Klein, Max, von Kleinstadt, in Bern,",
        "Mitglied des Verwaltungsrates. Tagebuch Nr. 1 (00000041 / CH-020.3.000.001-8)",
        "Example AG, in Zuerich. Eingetragene Personen: Muster, Hans, von Musterdorf, in",
        "Zuerich, Mitglied des Verwaltungsrates. Tagebuch Nr. 2 (00000042 / CH-020.3.000.000-0)",
        "Example Third AG, in Basel.",
    )
    answers = Answers(httpx2.Response(200, content=pdf))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        notice = await upstream.shab_archive.get_notice("42")

    assert notice is not None
    assert (notice.text, notice.register_id) == (
        "Example AG, in Zuerich. Eingetragene Personen: Muster, Hans, von Musterdorf, in "
        "Zuerich, Mitglied des Verwaltungsrates. Tagebuch Nr. 2 (00000042 / CH-020.3.000.000-0)",
        "02030000000",
    )


@pytest.mark.parametrize(
    ("lines", "text"),
    [
        (
            ["in La Chaux-", "de-Fonds. Mitglied des Verwaltungs-", "rates."],
            "in La Chaux-de-Fonds. Mitglied des Verwaltungsrates.",
        ),
        (["in Bourg-", "en-Bresse."], "in Bourg-en-Bresse."),
        (["in Basa-", "dingen-Schlattingen."], "in Basadingen-Schlattingen."),
    ],
)
async def test_keeps_a_hard_hyphen_and_drops_a_soft_one_at_a_line_end(
    upstream_settings: UpstreamSettings, lines: list[str], text: str
) -> None:
    pdf = pdf_of(*lines, "Tagesregister-Nr. 9 / CHE-000.000.000 / 00000042")
    answers = Answers(httpx2.Response(200, content=pdf))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        notice = await upstream.shab_archive.get_notice("42")

    assert notice is not None
    assert notice.text.startswith(text)


async def test_keeps_the_hyphen_of_a_double_name_broken_at_a_line_end(
    upstream_settings: UpstreamSettings,
) -> None:
    pdf = pdf_of(
        "Eingetragene Personen: Muster-",
        "Beispiel, Anna, von Musterdorf, in Bern, Mitglied des Verwaltungs-",
        "rates. Tagebuch Nr. 1 (00000042 / CH-020.3.000.000-0)",
    )
    answers = Answers(httpx2.Response(200, content=pdf))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        notice = await upstream.shab_archive.get_notice("42")

    assert notice is not None
    assert "Muster-Beispiel, Anna, von Musterdorf, in Bern, Mitglied des Verwaltungsrates." in (
        notice.text
    )


async def test_an_archive_notice_that_is_not_a_pdf_is_an_upstream_error(
    upstream_settings: UpstreamSettings,
) -> None:
    answers = Answers(httpx2.Response(200, content=b"not a pdf"))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        with pytest.raises(UpstreamError, match="Unexpected response"):
            await upstream.shab_archive.get_notice("42")


async def test_a_missing_archive_notice_is_none(upstream_settings: UpstreamSettings) -> None:
    answers = Answers(httpx2.Response(404))

    async with open_upstream(upstream_settings, httpx2.MockTransport(answers)) as upstream:
        assert await upstream.shab_archive.get_notice("42") is None
