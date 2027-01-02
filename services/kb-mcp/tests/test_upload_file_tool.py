"""upload_file behind FilesExtension, against a served stand-in for the stream route."""

import asyncio
import json
import logging
import re
import threading
from collections.abc import AsyncGenerator, Generator
from functools import partial
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import anyio
import anyio.to_thread
import pytest
import uvicorn
from fastmcp import Client, FastMCP
from fastmcp.server.middleware import Middleware
from fastmcp.tools import ToolResult
from key_value.aio.stores.memory import MemoryStore
from mcp.types import ElicitResult, Implementation
from mcp_configs import ElicitationSettings
from mcp_elicitation import create_request_state_security
from mcp_files import FilesExtension
from pydantic import HttpUrl
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from unique_sdk import APIConnectionError, APIError, InvalidRequestError
from unique_sdk._error import PermissionError as UniquePermissionError

from kb_mcp.elicitation import get_elicitation
from kb_mcp.http_client import install_pooled_http_client
from kb_mcp.settings import get_settings
from kb_mcp.tools.upload_file import upload_file
from tests.conftest import unique_ai_source

_TOOL = "kb_mcp.tools.upload_file.tool"
_BODY = b"quarterly numbers"
_SECRET = "write-key-placeholder"
_FILE = {
    "id": "file-1",
    "name": "report.txt",
    "mimeType": "text/plain",
    "size": len(_BODY),
}


@pytest.fixture
def downloads() -> list[str]:
    return []


@pytest.fixture
async def stream_url(downloads: list[str]) -> AsyncGenerator[str]:
    async def answer(request: Request) -> Response:
        downloads.append(request.url.path)
        return Response(_BODY)

    app = Starlette(routes=[Route("/stream", answer)])
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="critical"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/stream"
    server.should_exit = True
    await task


@pytest.fixture
def unique(monkeypatch) -> Generator[MagicMock]:
    """The Unique login and API calls. `upsert` and `put` see what reaches Unique."""
    fake = MagicMock()
    fake.bodies = []
    fake.upsert = MagicMock(
        return_value=MagicMock(
            id="cont_1", writeUrl="http://blob.test/w", readUrl="http://blob.test/r"
        )
    )

    def put(_url: str, *, data: Any, **_: Any) -> MagicMock:
        fake.bodies.append(data.read())
        return MagicMock(status_code=201)

    fake.put = MagicMock(side_effect=put)
    fake.folder = AsyncMock(return_value={"id": "scope_reports", "name": "Reports"})
    fake.path = AsyncMock(return_value={"folderPath": "/Reports/2026"})
    fake.search = AsyncMock(return_value=[])
    monkeypatch.setattr(
        f"{_TOOL}.get_unique_settings_async", AsyncMock(return_value=MagicMock())
    )
    monkeypatch.setattr(f"{_TOOL}.correlation_id", lambda *_: "cid")
    monkeypatch.setattr(f"{_TOOL}.unique_sdk.Folder.get_info_async", fake.folder)
    monkeypatch.setattr(f"{_TOOL}.unique_sdk.Folder.get_folder_path_async", fake.path)
    monkeypatch.setattr(f"{_TOOL}.search_contents_async", fake.search)
    monkeypatch.setattr(f"{_TOOL}.unique_sdk.Content.upsert", fake.upsert)
    monkeypatch.setattr(f"{_TOOL}.requests.put", fake.put)
    monkeypatch.setattr("kb_mcp.elicitation.build_storage", lambda _: MemoryStore())
    get_elicitation.cache_clear()
    fake.answer = "confirm"
    fake.questions = []
    yield fake
    get_elicitation.cache_clear()


def _found(
    key: str = "report.txt",
    title: str | None = "report.txt",
    url: str | None = None,
    state: str = "FINISHED",
) -> MagicMock:
    return MagicMock(
        id="cont_old", key=key, title=title, url=url, ingestion_state=state
    )


def _saved(unique: MagicMock) -> list[dict[str, Any]]:
    """The row and folder of each finalize call."""
    return [
        {**call.kwargs["input"], "scopeId": call.kwargs["scopeId"]}
        for call in unique.upsert.call_args_list
        if "fileUrl" in call.kwargs
    ]


async def _upload(
    stream_url: str,
    file: dict[str, Any] = _FILE,
    middleware: Middleware | None = None,
    unique: MagicMock | None = None,
    mode: str = "auto",
    can_ask: bool = True,
    folder_path: str = "Reports",
    client_name: str = "mcp",
    blocks: list[Any] | None = None,
    **arguments: str | bool,
) -> tuple[bool, str]:
    async def answer(message: str, *_: object) -> ElicitResult:
        if unique is not None:
            unique.questions.append(message)
        choice = unique.answer if unique is not None else "confirm"
        return ElicitResult(action="accept", content={"answer": choice})

    mcp = FastMCP(
        "kb-mcp-test",
        mask_error_details=True,
        middleware=[middleware] if middleware else [],
        request_state_security=create_request_state_security(ElicitationSettings()),
    )
    mcp.add_extension(FilesExtension(HttpUrl(stream_url)))
    mcp.add_tool(upload_file)
    link = {"fileId": "file-1", "url": f"{stream_url}?key={_SECRET}"}
    handler = answer if can_ask else None
    async with Client(
        mcp,
        mode=mode,
        elicitation_handler=handler,
        client_info=Implementation(name=client_name, version="1"),
    ) as client:
        result = await client.call_tool(
            "upload_file",
            {"file": file, "folder_path": folder_path, **arguments},
            meta={"unique.app/files": {"uploads": [link]}},
            raise_on_error=False,
        )
    if blocks is not None:
        blocks.extend(result.content)
    return bool(result.is_error), result.content[0].text


_NEW_KEY = r"report-[a-p]{12}\.txt"


async def test_adds_a_file_under_its_name_and_a_key_of_its_own(stream_url, unique):
    html = {**_FILE, "mimeType": "text/html"}

    is_error, text = await _upload(stream_url, html)

    assert (is_error, "Added report.txt" in text, "cont_1" in text) == (
        False,
        True,
        True,
    )
    (row,) = _saved(unique)
    assert re.fullmatch(_NEW_KEY, row.pop("key"))
    assert row == {
        "title": "report.txt",
        "mimeType": "text/plain",
        "byteSize": len(_BODY),
        "scopeId": "scope_reports",
    }
    assert unique.bodies == [_BODY]
    assert (
        unique.put.call_args.kwargs["headers"]["X-Ms-Blob-Content-Type"] == "text/plain"
    )
    assert unique.folder.await_args.kwargs["folderPath"] == "/Reports"


async def test_two_uploads_of_one_name_get_different_keys(stream_url, unique):
    await _upload(stream_url)
    await _upload(stream_url)

    assert len({row["key"] for row in _saved(unique)}) == 2


async def test_replace_with_no_search_hit_never_takes_the_plain_key(stream_url, unique):
    unique.search.return_value = []

    await _upload(stream_url, replace=True)

    (row,) = _saved(unique)
    assert row["key"] != "report.txt"


async def test_a_taken_name_stores_nothing(stream_url, unique, downloads):
    unique.search.return_value = [_found()]

    is_error, text = await _upload(stream_url, unique=unique)

    assert (is_error, "already exists" in text) == (True, True)
    assert (downloads, unique.upsert.call_count, unique.questions) == ([], 0, [])


@pytest.mark.parametrize("mode", ["legacy", "auto"])
async def test_replace_asks_then_saves_under_the_key_found(stream_url, unique, mode):
    unique.search.return_value = [_found(key="report-abcdefghijkl.txt")]

    is_error, text = await _upload(stream_url, unique=unique, mode=mode, replace=True)

    assert (is_error, "If the content changed, the old version is kept" in text) == (
        False,
        True,
    )
    assert set(unique.questions) == {
        'Replace "report.txt" in folder /Reports/2026 with the new file?'
    }
    (row,) = _saved(unique)
    assert (row["key"], row["title"]) == ("report-abcdefghijkl.txt", "report.txt")


@pytest.mark.parametrize("mode", ["legacy", "auto"])
@pytest.mark.parametrize("can_ask", [True, False])
async def test_replace_that_is_not_confirmed_saves_nothing(
    stream_url, unique, downloads, mode, can_ask
):
    unique.search.return_value = [_found()]
    unique.answer = "cancel"

    is_error, text = await _upload(
        stream_url, unique=unique, mode=mode, can_ask=can_ask, replace=True
    )

    assert (is_error, "The file was not replaced." in text) == (True, True)
    assert (downloads, unique.upsert.call_count) == ([], 0)


async def test_a_new_file_is_not_asked_about(stream_url, unique):
    await _upload(stream_url, unique=unique, replace=True)

    assert unique.questions == []


async def test_a_file_without_a_title_is_known_by_its_key(stream_url, unique):
    unique.search.return_value = [_found(title=None)]

    is_error, _ = await _upload(stream_url, unique=unique, replace=True)

    assert is_error is False
    (row,) = _saved(unique)
    assert row["key"] == "report.txt"


async def test_a_file_shown_under_another_name_is_not_touched(stream_url, unique):
    unique.search.return_value = [_found(title="Budget 2026.txt")]

    is_error, text = await _upload(stream_url, unique=unique, replace=True)

    assert (is_error, "Nothing was replaced" in text) == (False, True)
    assert unique.questions == []
    (row,) = _saved(unique)
    assert re.fullmatch(_NEW_KEY, row["key"])


@pytest.mark.parametrize(
    "synced",
    [
        _found(url="https://sharepoint.invalid/report.txt"),
        _found(key="site-1/item-2"),
    ],
)
async def test_a_synced_file_is_not_replaced(stream_url, unique, downloads, synced):
    unique.search.return_value = [synced]

    is_error, text = await _upload(stream_url, unique=unique, replace=True)

    assert (is_error, "cannot be replaced" in text) == (True, True)
    assert (downloads, unique.upsert.call_count, unique.questions) == ([], 0, [])


@pytest.mark.parametrize("state", ["QUEUED", "FAILED_PARSING"])
async def test_replacing_an_unfinished_upload_promises_no_old_version(
    stream_url, unique, state
):
    unique.search.return_value = [_found(state=state)]

    _, text = await _upload(stream_url, unique=unique, replace=True)

    assert "had not finished" in text
    assert "is kept" not in text


async def test_replace_with_nothing_found_adds_and_says_so(stream_url, unique):
    is_error, text = await _upload(stream_url, replace=True)

    assert (is_error, "the user has no file with that name" in text) == (False, True)
    (row,) = _saved(unique)
    assert re.fullmatch(_NEW_KEY, row["key"])


async def test_replace_with_several_found_stores_nothing(stream_url, unique, downloads):
    unique.search.return_value = [_found(key="a.txt"), _found(key="b.txt")]

    is_error, text = await _upload(stream_url, replace=True)

    assert (is_error, "Several files" in text) == (True, True)
    assert (downloads, unique.upsert.call_count) == ([], 0)


async def test_a_new_file_the_user_may_not_add_says_nothing_was_saved(
    stream_url, unique
):
    unique.upsert.side_effect = InvalidRequestError(
        "no access", "scopeId", http_status=400
    )

    is_error, text = await _upload(stream_url)

    assert (is_error, "Nothing was saved" in text) == (True, True)
    unique.put.assert_not_called()


@pytest.mark.parametrize("replace", [True, False])
async def test_an_unsure_first_upsert_does_not_claim_nothing_was_saved(
    stream_url, unique, replace
):
    # A replace has an entry already, and a lost connection may have created one.
    unique.search.return_value = [_found()] if replace else []
    unique.upsert.side_effect = (
        RuntimeError("500") if replace else APIConnectionError("lost")
    )

    _, text = await _upload(stream_url, unique=unique, replace=replace)

    assert "may already be in the folder" in text


async def test_the_question_shows_the_path_unique_returns(stream_url, unique):
    unique.search.return_value = [_found()]
    unique.answer = "cancel"

    await _upload(stream_url, unique=unique, folder_path="reports/", replace=True)

    assert "folder /Reports/2026 " in unique.questions[0]


async def test_a_scope_id_is_refused_before_any_lookup(stream_url, unique, downloads):
    is_error, text = await _upload(stream_url, folder_path="scope_reports")

    assert (is_error, "takes a folder path" in text) == (True, True)
    unique.folder.assert_not_called()
    unique.search.assert_not_called()
    assert downloads == []


async def test_the_question_names_the_folder_when_its_path_is_unknown(
    stream_url, unique
):
    unique.search.return_value = [_found()]
    unique.path.side_effect = RuntimeError("500")

    await _upload(stream_url, unique=unique, replace=True)

    assert unique.questions[0] == (
        'Replace "report.txt" in folder Reports with the new file?'
    )


async def test_a_new_file_looks_up_no_folder_path(stream_url, unique):
    await _upload(stream_url)

    unique.path.assert_not_awaited()


_UNIQUE_AI = "unique-ai-mcp-client-module-chat"


@pytest.mark.parametrize("mode", ["legacy", "auto"])
@pytest.mark.parametrize("client_name", [_UNIQUE_AI, "claude-code"])
@pytest.mark.parametrize("taken", [True, False])
async def test_the_answer_points_at_the_file(
    stream_url, unique, monkeypatch, mode, client_name, taken
):
    monkeypatch.setenv("UNIQUE_MCP_FRONTEND_BASE_URL", "https://kb.example.invalid")
    get_settings.cache_clear()
    unique.search.return_value = [_found()] if taken else []
    blocks: list[Any] = []

    is_error, _ = await _upload(
        stream_url, mode=mode, client_name=client_name, blocks=blocks
    )

    (block,) = blocks
    record = json.loads(block.text)
    content_id = "cont_old" if taken else "cont_1"
    link = (
        f"https://kb.example.invalid/knowledge-upload/scope_reports?file={content_id}"
    )
    if client_name == _UNIQUE_AI:
        link = f"unique://content/{content_id}"
    assert is_error is taken
    assert (record["title"], record["url"], record["content_id"]) == (
        "report.txt",
        link,
        content_id,
    )
    chunk, reference = unique_ai_source({"_meta": block.meta})
    assert (chunk.id, chunk.text) == (content_id, record["text"])
    assert ("already exists" if taken else "Added report.txt") in chunk.text
    assert (reference.source_id, reference.name, reference.url) == (
        content_id,
        "report.txt",
        f"unique://content/{content_id}",
    )


async def test_each_taken_file_gets_a_reference(stream_url, unique):
    unique.search.return_value = [_found(key="a.txt"), _found(key="b.txt")]
    blocks: list[Any] = []

    is_error, _ = await _upload(stream_url, blocks=blocks)

    assert (is_error, len(blocks)) == (True, 2)


@pytest.mark.parametrize(
    ("found", "offered"),
    [
        ([_found()], True),
        ([_found(url="https://sharepoint.invalid/report.txt")], False),
        ([_found(), _found(key="b.txt")], False),
    ],
)
async def test_offers_a_replace_only_when_one_can_work(
    stream_url, unique, found, offered
):
    unique.search.return_value = found

    _, text = await _upload(stream_url)

    assert ("or ask to replace it" in text) is offered
    assert "another file_name" in text


async def test_a_renamed_file_is_refused_without_claiming_it_is_synced(
    stream_url, unique
):
    unique.search.return_value = [_found(key="old-name.txt")]

    _, text = await _upload(stream_url, unique=unique, replace=True)

    assert "only a file whose stored name matches and that was not synced" in text


async def test_a_gateway_error_does_not_claim_nothing_was_saved(stream_url, unique):
    unique.upsert.side_effect = APIError("bad gateway", http_status=502)

    _, text = await _upload(stream_url)

    assert "may already be in the folder" in text


@pytest.mark.parametrize(
    "now",
    [
        [],
        [MagicMock(id="cont_other", key="report.txt", title="report.txt")],
        [_found(), _found()],
        [_found(url="https://sharepoint.invalid/report.txt")],
    ],
)
async def test_a_file_that_changed_during_the_question_is_not_replaced(
    stream_url, unique, downloads, now
):
    unique.search.side_effect = [[_found()], now]

    is_error, text = await _upload(
        stream_url, unique=unique, mode="legacy", replace=True
    )

    assert (is_error, "changed in this folder" in text) == (True, True)
    assert (len(unique.questions), downloads, unique.upsert.call_count) == (1, [], 0)


@pytest.mark.parametrize(
    ("file_name", "message"),
    [
        ("a/b.txt", "contains a path"),
        ("a\xa0b.txt", "cannot be printed"),
        ("\u00e9" * 126 + ".txt", "too long"),
    ],
)
async def test_refuses_an_unusable_name(stream_url, unique, file_name, message):
    is_error, text = await _upload(stream_url, file_name=file_name)

    assert (is_error, message in text) == (True, True)
    unique.upsert.assert_not_called()


async def test_an_unknown_folder_stores_nothing(stream_url, unique):
    unique.folder.side_effect = InvalidRequestError("no such folder", "folderPath")

    is_error, text = await _upload(stream_url)

    assert (is_error, "No folder found" in text) == (True, True)
    unique.upsert.assert_not_called()


async def test_a_failed_put_does_not_invite_a_retry(stream_url, unique, caplog):
    unique.put.side_effect = None
    unique.put.return_value = MagicMock(status_code=500)
    caplog.set_level(logging.INFO)

    is_error, text = await _upload(stream_url)

    assert (is_error, "unfinished entry may now hold this name" in text) == (True, True)
    assert "allowed" not in text
    assert "try again" not in text.lower()
    assert _saved(unique) == []
    assert "error_type=RuntimeError" in caplog.text


async def test_a_failed_save_keeps_the_link_secret(stream_url, unique, caplog):
    unique.put.side_effect = RuntimeError(f"PUT https://blob?key={_SECRET} failed")
    caplog.set_level(logging.INFO, logger="kb_mcp")
    caplog.set_level(logging.INFO, logger="fastmcp")

    is_error, text = await _upload(stream_url)

    assert is_error
    assert _SECRET not in text + caplog.text


async def test_declares_only_the_file_link_as_context():
    mcp = FastMCP("kb-mcp-test")
    mcp.add_tool(upload_file)
    async with Client(mcp) as client:
        (tool,) = await client.list_tools()

    assert tool.meta is not None
    assert tool.meta["unique.app/context-requirements"]["required"] == [
        "unique.app/files"
    ]


@pytest.mark.parametrize(
    ("arguments", "message", "saved"),
    [
        ({"file_name": "report.pdf"}, "Added report.pdf", ["report.pdf"]),
        ({"file_name": "x.exe"}, "The file name must end with", []),
        ({}, "The file has no name", []),
    ],
)
async def test_a_nameless_file_is_judged_by_file_name(
    stream_url, unique, downloads, arguments, message, saved
):
    nameless = {key: value for key, value in _FILE.items() if key != "name"}

    is_error, text = await _upload(stream_url, nameless, **arguments)

    assert (is_error, message in text) == (not saved, True)
    assert [row["title"] for row in _saved(unique)] == saved
    assert len(downloads) == len(saved)


class _Cancellable(Middleware):
    """Runs the call in a cancel scope the test can cancel, as the MCP server does."""

    scope: anyio.CancelScope

    async def on_call_tool(self, context, call_next):
        with anyio.CancelScope() as self.scope:
            return await call_next(context)
        return ToolResult(content="cancelled")


async def test_a_cancelled_call_keeps_the_file_until_the_save_returns(
    stream_url, unique
):
    saving, release = threading.Event(), threading.Event()
    paths: list[Path] = []

    def slow_put(_url: str, *, data: Any, **_: Any) -> MagicMock:
        paths.append(Path(data.name))
        saving.set()
        release.wait(timeout=10)
        return MagicMock(status_code=201)

    unique.put.side_effect = slow_put
    server = _Cancellable()
    async with anyio.create_task_group() as calls:
        calls.start_soon(partial(_upload, stream_url, middleware=server))
        try:
            await anyio.to_thread.run_sync(saving.wait, 10)
            server.scope.cancel()
            await anyio.wait_all_tasks_blocked()
            assert paths[0].exists()
        finally:
            release.set()

    assert not paths[0].exists()


async def test_a_second_transfer_waits_and_then_gives_up(
    stream_url, unique, downloads, monkeypatch
):
    monkeypatch.setattr(f"{_TOOL}._QUEUE_CUTOFF_SECONDS", 0.05)
    started, release = threading.Event(), threading.Event()

    def held_put(*_: object, **__: object) -> MagicMock:
        started.set()
        release.wait(5)
        return MagicMock(status_code=201)

    unique.put.side_effect = held_put
    first = asyncio.create_task(_upload(stream_url))
    assert await anyio.to_thread.run_sync(started.wait, 5)

    is_error, text = await _upload(stream_url)
    release.set()

    assert (is_error, "still being saved" in text, len(downloads)) == (True, True, 1)
    assert (await first)[0] is False
    assert (await _upload(stream_url))[0] is False


async def test_two_new_uploads_of_one_name_save_once(stream_url, unique, downloads):
    unique.search.side_effect = lambda **_: [_found()] if _saved(unique) else []
    release = threading.Event()

    def held_put(*_: object, **__: object) -> MagicMock:
        release.wait(5)
        return MagicMock(status_code=201)

    unique.put.side_effect = held_put
    first = asyncio.create_task(_upload(stream_url))
    while not unique.put.called:
        await asyncio.sleep(0.01)
    searches = unique.search.await_count
    second = asyncio.create_task(_upload(stream_url))
    while unique.search.await_count == searches:
        await asyncio.sleep(0.01)
    release.set()

    assert (await first)[0] is False
    is_error, text = await second
    assert (is_error, "changed in this folder" in text) == (True, True)
    assert (len(downloads), len(_saved(unique))) == (1, 1)


async def test_a_late_call_still_saves_when_nothing_else_is(
    stream_url, unique, monkeypatch
):
    monkeypatch.setattr(f"{_TOOL}._QUEUE_CUTOFF_SECONDS", 0)

    assert (await _upload(stream_url))[0] is False


@pytest.mark.parametrize(("configured", "seconds"), [(None, 60), ("90", 90)])
def test_the_question_waits_less_than_the_chat_call(
    unique, monkeypatch, configured, seconds
):
    monkeypatch.delenv("ELICITATION_TIMEOUT_BEFORE_CANCEL_SECONDS", raising=False)
    if configured:
        monkeypatch.setenv("ELICITATION_TIMEOUT_BEFORE_CANCEL_SECONDS", configured)
    elicitation = MagicMock()
    monkeypatch.setattr("kb_mcp.elicitation.Elicitation", elicitation)

    get_elicitation()

    assert elicitation.call_args.args[0].timeout_before_cancel_seconds == seconds


async def test_a_stalled_save_cannot_hold_the_slot_for_minutes(
    stream_url, unique, monkeypatch
):
    client = MagicMock()
    monkeypatch.setattr("kb_mcp.http_client.RequestsClient", client)
    monkeypatch.setattr("kb_mcp.http_client._installed", None)
    monkeypatch.setattr("unique_sdk.default_http_client", None)

    install_pooled_http_client(get_settings())
    await _upload(stream_url)

    timeouts = (
        client.call_args.kwargs["timeout"],
        unique.put.call_args.kwargs["timeout"],
    )
    assert timeouts == (20, 30)


@pytest.mark.parametrize(
    "failure",
    [APIConnectionError("lost"), UniquePermissionError("no", http_status=403)],
)
@pytest.mark.parametrize("replace", [False, True])
async def test_a_failure_after_the_first_upsert_does_not_blame_permissions(
    stream_url, unique, replace, failure
):
    unique.search.return_value = [_found()] if replace else []
    unique.upsert.side_effect = [unique.upsert.return_value, failure]

    _, text = await _upload(stream_url, unique=unique, replace=replace)

    assert text.startswith("The transfer did not finish.")
    assert "allowed" not in text
    assert ("Check the file in the folder" in text) == replace
    assert ("unfinished entry" in text) == (not replace)
