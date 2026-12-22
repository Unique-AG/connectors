from collections.abc import Iterator
from datetime import date
import re
from uuid import UUID
from xml.etree.ElementTree import Element
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
import httpx2
from mcp_openapi.retry import RetryPolicy
from pydantic import TypeAdapter

from swiss_registry_mcp.upstream.http import fetch
from swiss_registry_mcp.upstream.http import parse
from swiss_registry_mcp.upstream.http import UpstreamError
from swiss_registry_mcp.upstream.http import UpstreamNotFoundError
from swiss_registry_mcp.upstream.shab_models import Notice
from swiss_registry_mcp.upstream.shab_models import NoticeLanguage
from swiss_registry_mcp.upstream.shab_models import PublicationPage

# SHAB answers 400 to a page that reaches past its first 10,000 rows.
SHAB_MAX_ROWS = 10_000
_PAGE = TypeAdapter(PublicationPage)
_NEWEST_FIRST = "column:PUBLICATION_DATE|direction:DESC"
_MAX_NOTICE_DEPTH = 32
_MAX_FIELDS_CHARS = 1_000_000


class ShabClient:
    """The SHAB API's client. Each request is retried by `retry_policy` for at most `deadline`
    seconds.
    """

    def __init__(
        self, http: httpx2.AsyncClient, retry_policy: RetryPolicy, deadline: float
    ) -> None:
        self._http: httpx2.AsyncClient = http
        self._retry_policy: RetryPolicy = retry_policy
        self._deadline: float = deadline

    async def list_publications(
        self,
        *,
        page: int,
        size: int,
        uid: str | None = None,
        keyword: str | None = None,
        rubric: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        sub_rubric: str | None = None,
    ) -> PublicationPage:
        """One page of the published SHAB notices of the company `uid`, or whose text holds
        `keyword`, newest first. `uid` may be written with or without its separators.
        """
        params: dict[str, str | int] = {
            # Without it the API answers 401.
            "publicationStates": "PUBLISHED",
            "tenant": "shab",
            "pageRequest.page": page,
            "pageRequest.size": size,
            "pageRequest.sortOrders": _NEWEST_FIRST,
        }
        if uid is not None:
            params["uids"] = _formatted_uid(uid)
        if keyword is not None:
            params["keyword"] = keyword
        if rubric is not None:
            params["rubrics"] = rubric
        if date_from is not None:
            params["publicationDate.start"] = date_from.isoformat()
        if date_to is not None:
            params["publicationDate.end"] = date_to.isoformat()
        if sub_rubric is not None:
            params["subRubrics"] = sub_rubric
        request = self._http.build_request("GET", "/publications", params=params)
        return parse(
            _PAGE, await fetch(self._http, self._retry_policy, request, deadline=self._deadline)
        )

    async def get_notice(self, publication_id: UUID) -> Notice | None:
        request = self._http.build_request(
            "GET", f"/publications/{publication_id}/xml", headers={"Accept": "application/xml"}
        )
        try:
            content = await fetch(self._http, self._retry_policy, request, deadline=self._deadline)
        except UpstreamNotFoundError:
            return None
        return _parse_notice(content)


def _formatted_uid(uid: str) -> str:
    digits = re.sub(r"[^0-9]", "", uid)
    assert len(digits) == 9, "A UID has nine digits"
    return f"CHE-{digits[:3]}.{digits[3:6]}.{digits[6:]}"


def _parse_notice(body: bytes) -> Notice:
    try:
        root = fromstring(body)
    except (ParseError, DefusedXmlException) as error:
        raise UpstreamError(f"Unexpected response: {type(error).__name__}") from error
    content = root.find("content")
    if content is None:
        raise UpstreamError("Unexpected response: the notice has no content")
    text = content.findtext("publicationText")
    return Notice(
        publication_text=text,
        journal_number=content.findtext("journalNumber"),
        journal_date=_journal_date(content.findtext("journalDate")),
        capital_nominal=content.findtext("commonsNew/capital/nominal"),
        capital_paid=content.findtext("commonsNew/capital/paid"),
        company_uid=_company_uid(content.findtext("commonsNew/company/uid")),
        company_name=content.findtext("commonsNew/company/name"),
        language=_language(root.findtext("meta/language")),
        fields=[] if text else _leaves(content),
    )


def _company_uid(text: str | None) -> str | None:
    digits = re.sub(r"[^0-9]", "", text or "")
    return digits if len(digits) == 9 else None


def _language(text: str | None) -> NoticeLanguage | None:
    match text:
        case "de" | "fr" | "it":
            return text
        case _:
            return None


def _journal_date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError as error:
        raise UpstreamError("Unexpected response: journalDate is not a date") from error


def _leaves(content: Element) -> list[tuple[str, str]]:
    """Each element below `content` that holds text, as its path and text, in document order.
    Refuses a notice past `_MAX_NOTICE_DEPTH` or `_MAX_FIELDS_CHARS`: paths grow as depth x leaves.
    """
    leaves: list[tuple[str, str]] = []
    tags: list[str] = []
    stack: list[Iterator[Element]] = [iter(content)]
    size = 0
    while stack:
        child = next(stack[-1], None)
        if child is None:
            stack.pop()
            if tags:
                tags.pop()
            continue
        tags.append(child.tag)
        if len(tags) > _MAX_NOTICE_DEPTH:
            raise UpstreamError("Unexpected response: the notice nests too deeply to read")
        if child.text and child.text.strip():
            path, text = "/".join(tags), child.text.strip()
            size += len(path) + len(text)
            if size > _MAX_FIELDS_CHARS:
                raise UpstreamError("Unexpected response: the notice holds too much to read")
            leaves.append((path, text))
        if len(child):
            stack.append(iter(child))
        else:
            tags.pop()
    return leaves
