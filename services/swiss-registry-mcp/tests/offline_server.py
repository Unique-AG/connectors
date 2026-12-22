"""The server with fakes in place of Zefix and SHAB. The tests build it, and so does
`uv run poe architecture`, which lists its tools.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import json
from typing import cast

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
import httpx2
from mcp_configs import RetrySettings
from pydantic import AnyHttpUrl
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp import create_server
from swiss_registry_mcp.persistence import Base
from swiss_registry_mcp.persistence import Persistence
from swiss_registry_mcp.upstream import ShabSettings
from swiss_registry_mcp.upstream import UpstreamSettings
from swiss_registry_mcp.upstream import ZefixSettings

API = "https://zefix.example.com/api/v1"
SHAB_API = "https://shab.example.com/api/v1"
ARCHIVE_API = "https://shab-archive.example.com/api/v1"
HEAD_UID = "CHE-000.000.000"
HEAD_CHID = "CH-020-3000000-0"
HEAD_EHRAID = 1
MATCHES = 60
NO_RESULT = {"error": {"code": "API.ZFR.SEARCH.NORESULT"}}
LEGAL_FORMS = [
    {
        "id": 3,
        "name": {"de": "Aktiengesellschaft", "fr": "Société anonyme", "en": "Limited company"},
        "kurzform": {"de": "AG", "fr": "SA", "en": "Ltd"},
    },
    {"id": 7, "name": {"de": "Stiftung"}, "kurzform": {}},
]


def uid_of(number: int) -> str | None:
    """The UID with the eight digits of `number`, or None when no check digit fits them."""
    digits = [int(digit) for digit in f"{number:08d}"]
    check = -sum(w * d for w, d in zip((5, 4, 3, 2, 7, 6, 5, 4), digits, strict=True)) % 11
    if check > 9:  # noqa: PLR2004 - a remainder of 10 has no check digit
        return None
    text = f"{number:08d}{check}"
    return f"CHE-{text[:3]}.{text[3:6]}.{text[6:]}"


BRANCH_UIDS = [uid for uid in map(uid_of, range(1, 40)) if uid is not None][:30]


def row(ehraid: int, uid: str, name: str, **given: object) -> dict[str, object]:
    """A firm as a search lists it."""
    return {
        "name": name,
        "ehraid": ehraid,
        "uid": uid.replace("-", "").replace(".", ""),
        "uidFormatted": uid,
        "chid": None,
        "chidFormatted": None,
        "legalSeat": "Zürich",
        "registerOfficeId": 20,
        "legalFormId": 3,
        "status": "EXISTIEREND",
        "shabDate": "2026-01-05",
        "deleteDate": None,
        "cantonalExcerptWeb": f"https://register.example.com/excerpt?uid={uid}",
        **given,
    }


HEAD = row(HEAD_EHRAID, HEAD_UID, "Example AG", chid="CH02030000000", chidFormatted=HEAD_CHID)
# The same company's second seat, which Zefix's search lists under the same UID.
OTHER_SEAT = row(5, HEAD_UID, "Example SA", legalSeat="Example Town")
# The first branch is deleted.
BRANCHES = [
    row(
        100 + index,
        uid,
        "Example AG",
        legalSeat=f"Town {index}",
        legalFormId=9,
        status="GELOESCHT" if index == 0 else "EXISTIEREND",
    )
    for index, uid in enumerate(BRANCH_UIDS)
]
ADDRESS = {
    "organisation": "Example AG",
    "careOf": "",
    "street": "Examplestrasse",
    "houseNumber": "1",
    "addon": "",
    "poBox": "",
    "town": "Zürich",
    "swissZipCode": "8000",
    "country": "CH",
}


def detail(ehraid: int) -> dict[str, object] | None:
    if ehraid == HEAD_EHRAID:
        return {
            **HEAD,
            "purpose": "Holds participations.",
            "address": ADDRESS,
            "branchOffices": [*BRANCHES, BRANCHES[0]],
            "hasTakenOver": [row(2, "CHE-000.000.019", "Example Old AG", status="GELOESCHT")],
            "auditFirms": [row(3, "CHE-000.000.027", "Example Audit AG")],
            "oldNames": [{"name": "Example Holding AG", "sequenceNr": 1}],
            "unknownField": {"ignored": True},
        }
    branch = next((branch for branch in BRANCHES if branch["ehraid"] == ehraid), None)
    if branch is None:
        return None
    deleted = branch is BRANCHES[0]
    town = "" if deleted else branch["legalSeat"]
    empty = {"street": "", "houseNumber": "", "swissZipCode": ""} if deleted else {}
    return {
        **branch,
        "name": f"Example AG, branch in {branch['legalSeat']}",
        "address": {**ADDRESS, "town": town, **empty},
        "mainOffices": [HEAD],
    }


def search(body: dict[str, object]) -> httpx2.Response:
    name = str(body.get("name", "")).replace("-", "").replace(".", "")
    by_identifier = [
        firm for firm in [HEAD, OTHER_SEAT, *BRANCHES] if name in (firm["uid"], firm["chid"])
    ]
    if by_identifier:
        found = by_identifier
    elif name.startswith("Example") or not name:
        found = [row(1000 + index, HEAD_UID, f"Example {index} AG") for index in range(MATCHES)]
    else:
        return httpx2.Response(404, json=NO_RESULT)
    max_entries = int(str(body["maxEntries"]))
    return httpx2.Response(
        200,
        json={
            "list": found[:max_entries],
            "hasMoreResults": len(found) > max_entries,
            "offset": 0,
            "maxEntries": max_entries,
            "maxOffset": 123456,
        },
    )


NOTICE_ID = "00000000-0000-4000-8000-000000000001"
NOTICE_TEXT = "Example AG, in Zürich, CHE-000.000.000, Aktiengesellschaft. " * 3
NOTICE_XML = f"""<?xml version='1.0' encoding='UTF-8'?>
<HR02:publication xmlns:HR02="https://shab.ch/shab/HR02-export">
<meta><id>{NOTICE_ID}</id><language>de</language></meta>
<content>
  <journalNumber>1234</journalNumber>
  <journalDate>2026-01-05</journalDate>
  <publicationText>{NOTICE_TEXT}</publicationText>
  <commonsNew>
    <company><name>Example AG</name><uid>CHE-123.456.789</uid></company>
    <capital><nominal>100000.00</nominal><paid>50000.00</paid></capital>
  </commonsNew>
</content>
</HR02:publication>""".encode()


def publication(number: int, *, title: dict[str, str] | None = None) -> dict[str, object]:
    """A SHAB notice as a list of publications shows it."""
    return {
        "meta": {
            "id": f"00000000-0000-4000-8000-{number:012d}",
            "publicationNumber": f"HR02-{1_000_000_000 + number}",
            "publicationDate": f"2026-01-{10 - number:02d}T00:00:00.000Z",
            "rubric": "HR",
            "subRubric": "HR02",
            "title": {"de": "Mutation Example AG", "en": "Change Example AG"}
            if title is None
            else title,
        },
        "content": None,
    }


PUBLICATIONS = [publication(number) for number in (1, 2, 3)]


def fake_zefix(request: httpx2.Request) -> httpx2.Response:
    """Answers the three Zefix routes the tools call with fixed data."""
    path = request.url.path.removeprefix("/api/v1")
    if request.method == "POST" and path == "/firm/search.json":
        return search(cast(dict[str, object], json.loads(request.content)))
    if path == "/legalForm":
        return httpx2.Response(200, json=LEGAL_FORMS)
    if path.startswith("/firm/") and path.endswith("/withoutShabPub.json"):
        found = detail(int(path.split("/")[2]))
        return httpx2.Response(200, json=found) if found else httpx2.Response(404)
    return httpx2.Response(400)


def fake_shab(request: httpx2.Request) -> httpx2.Response:
    """Answers the two SHAB routes the tools call with fixed data."""
    if request.url.path == "/api/v1/publications":
        page = int(request.url.params["pageRequest.page"])
        size = int(request.url.params["pageRequest.size"])
        content = PUBLICATIONS[page * size : (page + 1) * size]
        return httpx2.Response(200, json={"content": content, "total": len(PUBLICATIONS)})
    if request.url.path == f"/api/v1/publications/{NOTICE_ID}/xml":
        return httpx2.Response(200, content=NOTICE_XML)
    return httpx2.Response(404)


def pdf_of(*lines: str) -> bytes:
    """A one-page PDF whose text layer holds `lines`, as the SHAB archive serves a notice."""

    def escaped(line: str) -> str:
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    shown = " ".join(f"({escaped(line)}) Tj T*" for line in lines)
    content = f"BT /F1 9 Tf 11 TL 40 800 Td {shown} ET"
    bodies = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
    ]
    document = "%PDF-1.4\n"
    offsets: list[int] = []
    for number, body in enumerate(bodies, 1):
        offsets.append(len(document))
        document += f"{number} 0 obj\n{body}\nendobj\n"
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    document += (
        f"xref\n0 {len(bodies) + 1}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {len(bodies) + 1} /Root 1 0 R >>\nstartxref\n{len(document)}\n%%EOF\n"
    )
    return document.encode("latin-1")


def fake_upstream(request: httpx2.Request) -> httpx2.Response:
    """Sends each request to the fake of the API its host names."""
    return fake_shab(request) if request.url.host == "shab.example.com" else fake_zefix(request)


def fake_upstream_settings(
    *, max_wait_seconds: float = 0, total_timeout_seconds: float = 45
) -> UpstreamSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see.
    Retries never wait, unless `max_wait_seconds` allows it.
    """
    retry = RetrySettings(
        max_attempts=3, max_wait_seconds=max_wait_seconds, statuses=frozenset({429, 503})
    )
    return UpstreamSettings(
        zefix=ZefixSettings(
            api_url=AnyHttpUrl(API),
            timeout_seconds=30,
            total_timeout_seconds=total_timeout_seconds,
            retry=retry,
        ),
        shab=ShabSettings(
            api_url=AnyHttpUrl(SHAB_API),
            archive_api_url=AnyHttpUrl(ARCHIVE_API),
            timeout_seconds=30,
            total_timeout_seconds=total_timeout_seconds,
            retry=retry,
        ),
    )


@asynccontextmanager
async def open_fake_persistence() -> AsyncGenerator[Persistence]:
    """SQLite in place of Postgres, which CI does not run."""
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield Persistence(database=async_sessionmaker(engine, expire_on_commit=False))
    await engine.dispose()


def build_server(
    upstream_settings: UpstreamSettings | None = None,
    upstream_transport: httpx2.MockTransport | None = None,
    *,
    persistence: Persistence | None = None,
    auth: AuthProvider | None = None,
    lookback_years: int = 10,
) -> FastMCP:
    """Every client of the server shares `persistence`, as the server's clients share the real
    stores. Without it, each lifespan opens a fresh fake.
    """

    @asynccontextmanager
    async def open_persistence() -> AsyncGenerator[Persistence]:
        if persistence is not None:
            yield persistence
            return
        async with open_fake_persistence() as fake:
            yield fake

    # The calls made here carry no token for the rate limit to count them under.
    return create_server(
        upstream_settings or fake_upstream_settings(),
        open_persistence,
        upstream_transport or httpx2.MockTransport(fake_upstream),
        auth=auth,
        rate_limit=None,
        persons=contexts.PersonSettings(lookback_years=lookback_years),
    )


@asynccontextmanager
async def offline_server() -> AsyncGenerator[FastMCP]:
    yield build_server()
