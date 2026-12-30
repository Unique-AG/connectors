from typing import cast

from fastmcp.exceptions import ToolError
from pydantic import AnyHttpUrl
import pytest

from tests.conftest import CallTool
from tests.conftest import Json
from tests.fake_unique import FakeUnique
from tests.offline_server import fake_upstream_settings
from unique_workspace_mcp.upstream import UpstreamSettings


def passages(found: Json) -> list[Json]:
    return cast(list[Json], found["passages"])


@pytest.fixture
def contract(unique: FakeUnique) -> str:
    """A contract in `/Legal/Contracts` and a report in `/Finance`, each with one passage."""
    contract = unique.add_file("/Legal/Contracts/acme.pdf", b"", mime_type="application/pdf")
    report = unique.add_file("/Finance/q3.docx", b"", mime_type="application/msword")
    unique.add_passage(
        contract,
        "<|document|>acme.pdf<|/document|>\nNotice is three months.",
        startPage=4,
        endPage=5,
    )
    unique.add_passage(report, "Revenue rose.", startPage=2, endPage=2)
    return contract


async def test_finds_passages_everywhere_and_says_where_they_are(
    call_tool: CallTool, contract: str, unique: FakeUnique
) -> None:
    found = await call_tool("search", query="notice period")

    assert found["left_out"] == 0
    assert passages(found)[0] == {
        "id": contract,
        "name": "acme.pdf",
        "path": "/Legal/Contracts/acme.pdf",
        "pages": "4-5",
        "link": None,
        "text": "Notice is three months.",
    }
    assert [(hit["path"], hit["pages"]) for hit in passages(found)[1:]] == [
        ("/Finance/q3.docx", "2")
    ]
    (request,) = unique.sent("POST", "/search/search")
    assert (request["searchString"], request["searchType"]) == ("notice period", "COMBINED")


@pytest.mark.usefixtures("contract")
async def test_searches_a_folder_with_everything_below_it(call_tool: CallTool) -> None:
    found = await call_tool("search", query="notice", path="/Legal")

    assert [hit["name"] for hit in passages(found)] == ["acme.pdf"]


async def test_searches_in_one_file(call_tool: CallTool, contract: str, unique: FakeUnique) -> None:
    found = await call_tool("search", query="notice", path="/Legal/Contracts/acme.pdf")

    assert [hit["id"] for hit in passages(found)] == [contract]
    assert unique.sent("POST", "/search/search")[0]["contentIds"] == [contract]


@pytest.mark.usefixtures("contract")
async def test_adds_the_filter_to_the_folder(call_tool: CallTool) -> None:
    word = {"path": ["mimeType"], "operator": "equals", "value": "application/msword"}
    either = {"or": [word, {"path": ["title"], "operator": "contains", "value": "acme"}]}

    everywhere = await call_tool("search", query="x", metadata_filter=either)
    in_legal = await call_tool("search", query="x", path="/Legal", metadata_filter=either)

    assert [hit["name"] for hit in passages(everywhere)] == ["acme.pdf", "q3.docx"]
    assert [hit["name"] for hit in passages(in_legal)] == ["acme.pdf"]


@pytest.mark.parametrize(
    "wrong",
    [
        {"department": "Legal"},
        {"path": "title", "operator": "equals", "value": "x"},
        {"path": ["title"], "operator": "like", "value": "x"},
        {"and": [{"path": ["title"]}]},
        {},
    ],
)
async def test_explains_a_filter_it_cannot_use(
    call_tool: CallTool, unique: FakeUnique, wrong: Json
) -> None:
    with pytest.raises(ToolError, match="metadata_filter needs path as a list"):
        _ = await call_tool("search", query="x", metadata_filter=wrong)

    assert unique.sent("POST", "/search/search") == []


async def test_leaves_out_what_would_make_the_answer_too_long(
    call_tool: CallTool, contract: str, unique: FakeUnique
) -> None:
    unique.passages.clear()
    for _ in range(3):
        unique.add_passage(contract, "x" * 45_000)

    found = await call_tool("search", query="x")

    assert (len(passages(found)), found["left_out"]) == (2, 1)
    assert passages(found)[0]["pages"] is None


async def test_keeps_a_passage_whose_folder_the_user_may_not_see(
    call_tool: CallTool, contract: str, unique: FakeUnique
) -> None:
    unique.failing[f"GET /folder/{unique.files[contract]['ownerId']}/path"] = 403

    found = await call_tool("search", query="notice")

    assert (passages(found)[0]["path"], passages(found)[0]["name"]) == (None, "acme.pdf")


class TestWhereTheAppIsKnown:
    @pytest.fixture
    def upstream_settings(self) -> UpstreamSettings:
        app_url = AnyHttpUrl("https://next.example.com")
        return fake_upstream_settings().model_copy(update={"app_url": app_url})

    async def test_links_to_the_file(
        self, call_tool: CallTool, contract: str, unique: FakeUnique
    ) -> None:
        found = await call_tool("search", query="notice")

        folder = unique.files[contract]["ownerId"]
        assert passages(found)[0]["link"] == (
            f"https://next.example.com/knowledge-upload/{folder}?file={contract}"
        )
