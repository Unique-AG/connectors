from collections.abc import Iterator
from datetime import datetime
from datetime import UTC
import re

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from mcp_configs import ServerSettings
import pytest
from sqlalchemy import select
from sqlalchemy import update
from starlette.testclient import TestClient

from tests.conftest import CallTool
from tests.fake_unique import FakeUnique
from tests.offline_server import fake_links
from tests.offline_server import SIGNED_IN
from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp import http_app
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.persistence import TransferLinkRow


@pytest.fixture
def browser(server: FastMCP, server_settings: ServerSettings) -> Iterator[TestClient]:
    app = http_app(server, server_settings)
    with TestClient(app, base_url=server_settings.base_url) as client:
        yield client


async def link(call_tool: CallTool, tool: str, **arguments: object) -> str:
    return str((await call_tool(tool, **arguments))["url"])


async def test_uploads_any_file_through_the_link(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    _ = unique.add_folder("/A")
    url = await link(call_tool, "upload_file", path="/A/logo.png")

    answer = browser.put(url, content=b"\x89PNG")

    assert answer.status_code == 201
    assert answer.json()["path"] == "/A/logo.png"
    assert unique.stored[answer.json()["id"]] == b"\x89PNG"
    assert unique.files[answer.json()["id"]]["mimeType"] == "image/png"


async def test_the_upload_link_opens_a_page_in_a_browser(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    _ = unique.add_folder("/A")
    url = await link(call_tool, "upload_file", path="/A/<img src=x>.png")

    page = browser.get(url)

    assert page.status_code == 200
    assert "/A/&lt;img src=x&gt;.png" in page.text
    nonce = re.search(r'<script nonce="([^"]+)">', page.text)
    assert nonce is not None
    assert f"script-src 'nonce-{nonce[1]}'" in page.headers["Content-Security-Policy"]


async def test_downloads_the_stored_bytes_as_an_attachment(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    _ = unique.add_file('/A/Übersicht "1".html', b"<script>", mime_type="text/html")
    url = await link(call_tool, "download_file", path='/A/Übersicht "1".html')

    answer = browser.get(url)

    assert answer.content == b"<script>"
    assert answer.headers["Content-Disposition"] == (
        "attachment; filename*=utf-8''%C3%9Cbersicht%20%221%22.html"
    )
    assert answer.headers["Cache-Control"] == "no-store"
    assert answer.headers["X-Content-Type-Options"] == "nosniff"


async def test_the_link_acts_as_the_user_who_asked_for_it(
    unique: FakeUnique, browser: TestClient, persistence: Persistence
) -> None:
    file = unique.add_file("/A/a.txt", b"a")
    other = SIGNED_IN.model_copy(update={"user_id": "user-2"})
    ticket = contexts.DownloadTicket(user=other, content_id=file)
    url = (await fake_links(persistence.database).issue(ticket)).url

    assert (browser.get(url)).status_code == 200
    assert {request.headers["x-user-id"] for request in unique.requests} == {"user-2"}


@pytest.mark.parametrize("ticket", ["made-up", "%C3%A9"])
def test_refuses_a_link_it_did_not_issue(browser: TestClient, ticket: str) -> None:
    assert (browser.get(f"/files/{ticket}")).status_code == 410
    assert (browser.put(f"/files/{ticket}", content=b"x")).status_code == 410


async def test_refuses_an_expired_link(
    call_tool: CallTool,
    unique: FakeUnique,
    browser: TestClient,
    *,
    persistence: Persistence,
) -> None:
    _ = unique.add_file("/A/a.txt", b"a")
    url = await link(call_tool, "download_file", path="/A/a.txt")
    async with persistence.database.begin() as session:
        _ = await session.execute(update(TransferLinkRow).values(expires_at=datetime.now(UTC)))

    assert (browser.get(url)).status_code == 410


async def test_a_download_link_takes_no_upload(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    file = unique.add_file("/A/a.txt", b"a")
    url = await link(call_tool, "download_file", path="/A/a.txt")

    assert (browser.put(url, content=b"x")).status_code == 410
    assert unique.stored[file] == b"a"


async def test_refuses_a_file_over_the_limit(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    _ = unique.add_folder("/A")
    url = await link(call_tool, "upload_file", path="/A/big.bin")

    assert (browser.put(url, content=b"x" * 1001)).status_code == 413
    assert unique.files == {}


async def test_an_upload_link_replaces_nothing_unless_asked_to(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    _ = unique.add_folder("/A")
    url = await link(call_tool, "upload_file", path="/A/a.txt")
    file = unique.add_file("/A/a.txt", b"came first")

    answer = browser.put(url, content=b"late")

    assert answer.status_code == 409
    assert unique.stored[file] == b"came first"


async def test_an_upload_link_replaces_only_the_file_that_was_there(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    file = unique.add_file("/A/a.txt", b"old")
    links = [
        await link(call_tool, "upload_file", path="/A/a.txt", overwrite=True) for _ in range(3)
    ]

    assert browser.put(links[0], content=b"new").status_code == 201
    assert unique.stored[file] == b"new"

    del unique.files[file]
    assert browser.put(links[1], content=b"late").status_code == 409
    assert unique.files == {}

    other = unique.add_file("/A/a.txt", b"another file")
    answer = browser.put(links[2], content=b"late")

    assert (answer.status_code, unique.stored[other]) == (409, b"another file")
    assert "no longer at /A/a.txt" in answer.text


async def test_an_upload_link_is_for_the_folder_it_was_made_for(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    folder = unique.add_folder("/A")
    url = await link(call_tool, "upload_file", path="/A/a.txt")
    unique.folders[folder]["name"] = "Moved away"
    _ = unique.add_folder("/A")

    answer = browser.put(url, content=b"private")

    assert answer.status_code == 409
    assert "no longer the folder this file was meant for" in answer.text
    assert unique.files == {}


async def test_refuses_a_link_to_a_place_that_cannot_take_a_file(call_tool: CallTool) -> None:
    with pytest.raises(ToolError, match="no folder /Nope"):
        await call_tool("upload_file", path="/Nope/a.txt")


async def test_answers_a_failed_transfer_without_the_upstreams_error(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    file = unique.add_file("/A/a.txt", b"a")
    url = await link(call_tool, "download_file", path="/A/a.txt")
    unique.failing[f"GET /content/{file}/file"] = 500

    answer = browser.get(url)

    assert answer.status_code == 502
    assert "internal detail" not in answer.text


async def test_a_download_link_works_once(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    _ = unique.add_file("/A/a.txt", b"a")
    url = await link(call_tool, "download_file", path="/A/a.txt")

    # Neither of these is the download.
    assert browser.head(url).status_code == 405
    assert browser.put(url, content=b"x").status_code == 410
    assert [browser.get(url).status_code for _ in range(2)] == [200, 410]


async def test_an_upload_link_works_once_but_its_page_opens_before(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    _ = unique.add_folder("/A")
    url = await link(call_tool, "upload_file", path="/A/a.txt")

    assert [browser.get(url).status_code for _ in range(2)] == [200, 200]
    assert [browser.put(url, content=b"a").status_code for _ in range(2)] == [201, 410]
    assert browser.get(url).status_code == 410


async def test_a_failed_transfer_uses_the_link_up(
    call_tool: CallTool, unique: FakeUnique, browser: TestClient
) -> None:
    file = unique.add_file("/A/a.txt", b"a")
    url = await link(call_tool, "download_file", path="/A/a.txt")
    unique.failing[f"GET /content/{file}/file"] = 500

    assert [browser.get(url).status_code for _ in range(2)] == [502, 410]


async def test_the_sign_in_is_neither_in_the_link_nor_readable_in_the_database(
    persistence: Persistence,
) -> None:
    user = SIGNED_IN.model_copy(update={"access_token": "the-access-token"})
    links = fake_links(persistence.database)
    issued = await links.issue(contexts.DownloadTicket(user=user, content_id="cont_1"))
    key = issued.url.rpartition("/")[2]
    async with persistence.database() as session:
        row = (await session.scalars(select(TransferLinkRow))).one()

    assert len(key) == 43
    assert key not in row.key_hash
    assert b"the-access-token" not in row.sealed
    assert (await links.use(key)).user.access_token == "the-access-token"
    async with persistence.database() as session:
        assert (await session.scalars(select(TransferLinkRow))).all() == []
