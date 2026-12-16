import asyncio
from datetime import date
from io import BytesIO
import logging
import re

import httpx2
from mcp_openapi.retry import RetryPolicy
from pydantic import TypeAdapter
from pypdf import PdfReader

from swiss_registry_mcp.upstream.http import fetch
from swiss_registry_mcp.upstream.http import parse
from swiss_registry_mcp.upstream.http import UpstreamError
from swiss_registry_mcp.upstream.http import UpstreamNotFoundError
from swiss_registry_mcp.upstream.shab_models import ArchiveNotice
from swiss_registry_mcp.upstream.shab_models import ArchivePage

# pypdf warns that it lacks fontTools for every archive PDF, whose text it reads correctly.
logging.getLogger("pypdf").setLevel(logging.ERROR)

_PAGE = TypeAdapter(ArchivePage)
_ID = r"CHE-\s?\d{3}\.\d{3}\.\d{3}|CH-\s?\d{3}\.\d\.\d{3}\.\d{3}-\d"
# A notice's closing line: `(00000001 / CH-…)` until 2009, `/ CHE-… / 00000002` after.
_CLOSING = re.compile(rf"\((\d+) / ({_ID})\)|/ ({_ID}) / (\d+)\b")
_BROKEN_WORD = re.compile(
    r"-\n(?=[a-zäöüàâçéèêëîïôû])(?!(?:de|du|des|la|le|les|sur|sous|en|aux)-\w)"
)
# A long notice runs to about 5 pages; this bounds the text extraction.
_MAX_PAGES = 20


class ShabArchiveClient:
    """The SHAB archive of the notices from 2002 to August 2018, listed by keyword and served as
    PDFs. Each request is retried by `retry_policy` for at most `deadline` seconds.
    """

    def __init__(
        self, http: httpx2.AsyncClient, retry_policy: RetryPolicy, deadline: float
    ) -> None:
        self._http: httpx2.AsyncClient = http
        self._retry_policy: RetryPolicy = retry_policy
        self._deadline: float = deadline

    async def search(
        self, keyword: str, *, page: int, size: int, date_to: date | None = None
    ) -> ArchivePage:
        """One page of the notices whose text holds `keyword`, newest first. The archive
        ignores `uids` and `language`; a UID or a dotted CH-ID works as a keyword.
        """
        params: dict[str, str | int] = {
            "tenant": "shab",
            "keyword": keyword,
            "pageRequest.page": page,
            "pageRequest.size": size,
        }
        if date_to is not None:
            params["publicationDate.end"] = date_to.isoformat()
        request = self._http.build_request("GET", "/archive/public", params=params)
        return parse(
            _PAGE, await fetch(self._http, self._retry_policy, request, deadline=self._deadline)
        )

    async def get_notice(self, archive_id: str) -> ArchiveNotice | None:
        assert re.fullmatch(r"\w+", archive_id), "An archive id is a word"
        request = self._http.build_request(
            "GET",
            f"/archive/{archive_id}/pdf",
            params={"tenant": "shab"},
            headers={"Accept": "application/pdf"},
        )
        try:
            content = await fetch(self._http, self._retry_policy, request, deadline=self._deadline)
        except UpstreamNotFoundError:
            return None
        return _notice(await asyncio.to_thread(_pdf_text, content), archive_id)


def _pdf_text(content: bytes) -> str:
    try:
        pages = PdfReader(BytesIO(content)).pages
        if len(pages) > _MAX_PAGES:
            raise UpstreamError(f"Unexpected response: the notice has {len(pages)} pages")
        text = "\n".join(page.extract_text() for page in pages)
    except UpstreamError:
        raise
    except Exception as error:  # noqa: BLE001 - pypdf raises many types on malformed bytes
        raise UpstreamError(f"Unexpected response: {type(error).__name__}") from error
    # A hyphen that stays, as in Zihlschlacht-Sitterdorf or La Chaux-de-Fonds, joins its two lines
    # without a space.
    return " ".join(_BROKEN_WORD.sub("", text).replace("-\n", "-").split())


def _notice(text: str, archive_id: str) -> ArchiveNotice:
    """The notice whose closing line names `archive_id`. A PDF may hold other notices, so it
    starts after the closing line before it.
    """
    number = int(re.sub(r"\D.*", "", archive_id) or "0")
    start = 0
    for closing in _CLOSING.finditer(text):
        if int(closing[1] or closing[4]) == number:
            register_id = re.sub(r"[^0-9]", "", closing[2] or closing[3])
            return ArchiveNotice(text=text[start : closing.end()].strip(), register_id=register_id)
        start = closing.end()
    return ArchiveNotice(text=text, register_id=None)
