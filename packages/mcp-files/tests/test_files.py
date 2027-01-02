import base64
import hashlib
import json
import tempfile
from pathlib import Path

import pytest
from mcp.client.client import Client
from pydantic import TypeAdapter

from mcp_files.models import ToolParameters
from tests.conftest import BODY
from tests.conftest import Connector
from tests.conftest import Ingestion

INTERNAL = (
    "The file could not be transferred because of an internal error. Nothing was sent. "
    "Not retryable."
)


def file_argument(**changes: object) -> dict[str, object]:
    return {
        "id": "file-1",
        "name": "report.pdf",
        "mimeType": "application/pdf",
        "size": len(BODY),
        **changes,
    }


def links(url: str, **changes: object) -> dict[str, object]:
    return {"uploads": [{"fileId": "file-1", "url": url, **changes}]}


async def test_streams_the_file_to_the_tool(
    connector: Connector, ingestion: Ingestion, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    digest = base64.urlsafe_b64encode(hashlib.sha256(BODY).digest()).decode().rstrip("=")
    file = file_argument(digest={"algorithm": "sha-256", "value": digest})
    meta = links(f"{ingestion.url}?key=a%2Bb%2Fc%3D", headers={"If-Match": '"v1"'})

    assert await connector.call(file, meta) == (False, BODY.decode())
    (request,) = ingestion.requests
    assert request.query_params["key"] == "a+b/c="
    assert request.headers["if-match"] == '"v1"'
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"size": 0}, "report.pdf is empty."),
        ({"size": 2_500_000}, "report.pdf is 2.5 MB. This tool accepts up to 1.0 KB."),
        (
            {"name": "data.zip", "mimeType": "application/zip"},
            "data.zip is a .zip file. This tool accepts: .pdf, text/*.",
        ),
        ({"size": -1}, INTERNAL),
    ],
)
async def test_refuses_bad_metadata_before_the_tool_runs(
    connector: Connector, ingestion: Ingestion, changes: dict[str, object], message: str
) -> None:
    result = await connector.call(file_argument(**changes), links(f"{ingestion.url}?key=k"))

    assert result == (True, message)
    assert (connector.ran, ingestion.requests) == ([], [])


async def test_asks_for_a_file_when_none_is_given(connector: Connector) -> None:
    assert await connector.call(None) == (True, "No file was given. Pass a file from this chat.")
    assert connector.ran == []


@pytest.mark.parametrize("meta", [None, {}, {"uploads": []}, {"uploads": "x"}, "x"])
async def test_refuses_a_file_without_a_link(connector: Connector, meta: object) -> None:
    assert await connector.call(file_argument(), meta) == (True, INTERNAL)
    assert connector.ran == []


@pytest.mark.parametrize(
    ("find", "replace"),
    [
        ("127.0.0.1", "localhost"),
        ("http://", "https://"),
        ("http://", "http://user:pass@"),
        ("/scoped/stream", "/graphql"),
        ("/scoped/stream", "/scoped/stream/../../graphql"),
        ("?key=k", ""),
        ("?key=k", "?key=k&key=other"),
        ("?key=k", "?key=k&chatId=1"),
    ],
)
async def test_refuses_a_link_to_anywhere_else(
    connector: Connector, ingestion: Ingestion, find: str, replace: str
) -> None:
    url = f"{ingestion.url}?key=k".replace(find, replace)

    assert await connector.call(file_argument(), links(url)) == (True, INTERNAL)
    assert (connector.ran, ingestion.requests) == ([], [])


async def test_refuses_identity_headers(connector: Connector, ingestion: Ingestion) -> None:
    meta = links(f"{ingestion.url}?key=k", headers={"x-user-id": "someone-else"})

    assert await connector.call(file_argument(), meta) == (True, INTERNAL)
    assert ingestion.requests == []


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (302, INTERNAL),
        (400, INTERNAL),
        (404, "report.pdf no longer exists. Add it to the chat again."),
        (410, "report.pdf could not be read: its link expired. Call this tool again."),
        (412, "report.pdf changed after this call started. Call this tool again."),
        (500, "The file service is unavailable. Try again shortly."),
    ],
)
async def test_explains_a_failed_read(
    connector: Connector, ingestion: Ingestion, status: int, message: str
) -> None:
    ingestion.status, ingestion.headers = status, {"location": "/elsewhere"}

    result = await connector.call(file_argument(), links(f"{ingestion.url}?key=k"))

    assert result == (True, message)
    assert len(ingestion.requests) == 1


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"size": len(BODY) - 1}, "report.pdf is larger than announced."),
        (
            {"size": len(BODY) + 1},
            "report.pdf did not arrive completely. Call this tool again.",
        ),
        (
            {"digest": {"algorithm": "sha-256", "value": "AAAA"}},
            "report.pdf failed its integrity check.",
        ),
    ],
)
async def test_refuses_bytes_that_do_not_match(
    connector: Connector, ingestion: Ingestion, changes: dict[str, object], message: str
) -> None:
    result = await connector.call(file_argument(**changes), links(f"{ingestion.url}?key=k"))

    assert result == (True, message)


async def test_never_logs_the_key(
    connector: Connector, ingestion: Ingestion, caplog: pytest.LogCaptureFixture
) -> None:
    ingestion.status = 500
    await connector.call(file_argument(), links(f"{ingestion.url}?key=SECRET"))
    await connector.call(file_argument(), links("http://elsewhere/?key=SECRET"))

    ours = [r.getMessage() for r in caplog.records if r.name.startswith("mcp_files")]
    assert len(ours) == 2
    assert "SECRET" not in "".join(ours)


async def test_publishes_optional_fields_without_null_and_bounds_the_id(
    connector: Connector,
) -> None:
    async with Client(connector.url, mode=connector.mode) as client:
        (tool,) = (await client.list_tools()).tools
    file = ToolParameters.model_validate(tool.input_schema).properties["file"]
    properties = TypeAdapter(dict[str, dict[str, object]]).validate_python(file["properties"])

    assert properties["id"]["maxLength"] == 128
    assert (properties["name"]["type"], properties["digest"]["type"]) == ("string", "object")
    assert '"null"' not in json.dumps(file)


@pytest.mark.parametrize("changes", [{"name": None}, {"digest": None}, {"id": "x" * 129}])
async def test_refuses_a_null_or_an_overlong_id(
    connector: Connector, ingestion: Ingestion, changes: dict[str, object]
) -> None:
    result = await connector.call(file_argument(**changes), links(f"{ingestion.url}?key=k"))

    assert result == (True, INTERNAL)
    assert (connector.ran, ingestion.requests) == ([], [])


async def test_leaves_a_nameless_file_to_the_tool(
    connector: Connector, ingestion: Ingestion
) -> None:
    file = file_argument(mimeType="application/zip")
    del file["name"]

    assert await connector.call(file, links(f"{ingestion.url}?key=k")) == (False, BODY.decode())


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"data": "eA=="}, "Inline file data is not supported. Send the file through node-chat."),
        ({"size": True}, INTERNAL),
        ({"size": 1_001}, "report.pdf is 1001 bytes. This tool accepts up to 1000 bytes."),
    ],
)
async def test_refuses_inline_data_a_loose_size_and_names_a_close_one_in_bytes(
    connector: Connector, ingestion: Ingestion, changes: dict[str, object], message: str
) -> None:
    result = await connector.call(file_argument(**changes), links(f"{ingestion.url}?key=k"))

    assert result == (True, message)
    assert ingestion.requests == []


@pytest.mark.parametrize("value", ["\u00e9", "a\r\nb"])
async def test_refuses_a_header_value_that_is_not_printable_ascii(
    connector: Connector, ingestion: Ingestion, value: str
) -> None:
    meta = links(f"{ingestion.url}?key=k", headers={"If-Match": value})

    assert await connector.call(file_argument(), meta) == (True, INTERNAL)
    assert ingestion.requests == []
