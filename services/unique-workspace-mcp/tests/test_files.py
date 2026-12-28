import contextlib
from typing import cast

from fastmcp.exceptions import ToolError
import pytest

from tests.conftest import CallTool
from tests.conftest import Json
from tests.fake_unique import FakeUnique


@pytest.fixture
def reports(unique: FakeUnique) -> str:
    """`/Finance/Reports` with a file, a folder below it and a sibling."""
    _ = unique.add_file("/Finance/Reports/q3.txt", b"Revenue rose.")
    _ = unique.add_file("/Finance/Reports/2025/old.txt", b"Old.")
    _ = unique.add_folder("/Legal")
    return unique.add_folder("/Finance/Reports")


def names(listing: Json, key: str = "entries") -> list[str]:
    return [str(entry["path"]) for entry in cast(list[Json], listing[key])]


@pytest.mark.usefixtures("reports")
class TestLookingAround:
    async def test_lists_the_top_folders_at_the_root(self, call_tool: CallTool) -> None:
        assert names(await call_tool("ls")) == ["/Finance", "/Legal"]

    async def test_lists_only_what_is_directly_in_a_folder(self, call_tool: CallTool) -> None:
        listing = await call_tool("ls", path="/Finance/Reports/")

        assert names(listing) == ["/Finance/Reports/2025", "/Finance/Reports/q3.txt"]
        assert listing["next_offset"] is None

    async def test_pages_from_the_folders_into_the_files(self, call_tool: CallTool) -> None:
        first = await call_tool("ls", path="/Finance/Reports", limit=1)
        second = await call_tool("ls", path="/Finance/Reports", limit=1, offset=1)

        assert (names(first), first["next_offset"]) == (["/Finance/Reports/2025"], 1)
        assert (names(second), second["next_offset"]) == (["/Finance/Reports/q3.txt"], None)

    async def test_takes_an_id_in_place_of_a_path(self, call_tool: CallTool, reports: str) -> None:
        assert (await call_tool("ls", path=reports))["path"] == "/Finance/Reports"

    async def test_draws_the_tree(self, call_tool: CallTool) -> None:
        drawn = await call_tool("tree", path="/Finance", depth=3)

        assert drawn["tree"] == (
            "/Finance\n└── Reports/\n    ├── 2025/\n    │   └── old.txt\n    └── q3.txt"
        )
        assert drawn["truncated"] is False

    async def test_says_what_a_cut_tree_leaves_out(self, call_tool: CallTool) -> None:
        drawn = await call_tool("tree", path="/Finance", depth=3, max_entries=2)

        assert drawn["tree"] == "/Finance\n└── Reports/\n    ├── 2025/\n    └── … 1 more"
        assert drawn["truncated"] is True

    async def test_finds_a_file_below_the_folder_by_part_of_its_name(
        self, call_tool: CallTool
    ) -> None:
        everywhere = await call_tool("find", name="old")
        elsewhere = await call_tool("find", name="old", path="/Legal")

        assert names(everywhere, "files") == ["/Finance/Reports/2025/old.txt"]
        assert names(elsewhere, "files") == []

    @pytest.mark.parametrize(
        "name", ["ANNUAL 2025", "2025 annual", "über", "(final)", "u\u0308ber"]
    )
    async def test_finds_a_file_by_words_in_any_order_and_case(
        self, call_tool: CallTool, unique: FakeUnique, name: str
    ) -> None:
        _ = unique.add_file("/Legal/Annual Übersicht 2025 (final).txt", b"x")
        _ = unique.add_file("/Legal/Annual 2024 final.txt", b"x")

        found = await call_tool("find", name=name)

        assert names(found, "files") == ["/Legal/Annual Übersicht 2025 (final).txt"]

    async def test_finds_a_renamed_file_by_its_new_name_only(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_file("/Legal/new.txt", b"", key="before.txt")

        assert names(await call_tool("find", name="before"), "files") == []
        assert names(await call_tool("find", name="new"), "files") == ["/Legal/new.txt"]

    @pytest.mark.parametrize("path", ["/Nope", "/Finance/nope.txt", "/Nope/q3.txt"])
    async def test_says_when_nothing_is_there(self, call_tool: CallTool, path: str) -> None:
        with pytest.raises(ToolError, match=f"no file or folder at {path}"):
            await call_tool("stat", path=path)

    async def test_refuses_to_climb_out_of_a_path(self, call_tool: CallTool) -> None:
        with pytest.raises(ToolError, match="without `.` or `..`"):
            await call_tool("ls", path="/Finance/../Legal")


class TestReading:
    async def test_reads_a_text_file_in_parts(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_file("/A/note.md", "Grüezi mitenand".encode(), mime_type="text/markdown")

        first = await call_tool("read_file", path="/A/note.md", max_chars=6)
        rest = await call_tool("read_file", path="/A/note.md", offset=first["next_offset"])

        assert (first["text"], first["source"], first["total_chars"]) == ("Grüezi", "file", 15)
        assert (rest["text"], rest["next_offset"]) == (" mitenand", None)

    @pytest.mark.parametrize(
        ("content", "mime_type"),
        [
            ("Zürich".encode(), "text/plain"),
            ("Zürich".encode("utf-8-sig"), "text/plain; charset=utf-8"),
            ("Zürich".encode("utf-16"), "text/plain"),
            ("Zürich".encode("utf-16"), "text/plain; charset=utf-16"),
            ("Zürich".encode("latin-1"), 'text/csv; charset="ISO-8859-1"'),
        ],
    )
    async def test_reads_a_text_file_in_its_own_encoding(
        self, call_tool: CallTool, unique: FakeUnique, *, content: bytes, mime_type: str
    ) -> None:
        _ = unique.add_file("/A/a.txt", content, mime_type=mime_type)

        assert (await call_tool("read_file", path="/A/a.txt"))["text"] == "Zürich"

    async def test_refuses_an_encoding_it_does_not_know(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_file("/A/a.txt", b"a", mime_type="text/plain; charset=klingon")

        with pytest.raises(ToolError, match="encoding this service cannot read, klingon"):
            await call_tool("read_file", path="/A/a.txt")

    async def test_reads_a_document_as_the_text_unique_extracted(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        file = unique.add_file("/A/q3.pdf", b"%PDF", mime_type="application/pdf")
        unique.chunks[file] = [
            {"text": "second", "order": 2},
            {"text": "<|document|>q3.pdf<|/document|>first", "order": 1},
        ]

        read = await call_tool("read_file", path="/A/q3.pdf")

        assert (read["text"], read["source"]) == ("first\nsecond", "extracted")

    async def test_says_when_a_document_has_no_text(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_file("/A/scan.pdf", b"%PDF", mime_type="application/pdf")

        with pytest.raises(ToolError, match=r"no text for /A/scan\.pdf"):
            await call_tool("read_file", path="/A/scan.pdf")

    async def test_waits_while_unique_prepares_the_file(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_file("/A/note.txt", b"ready")
        unique.preparing = 2

        assert (await call_tool("read_file", path="/A/note.txt"))["text"] == "ready"


class TestWriting:
    @pytest.mark.parametrize("content", [b"another file", b""])
    @pytest.mark.parametrize("replacing", [True, False])
    async def test_leaves_a_file_alone_that_takes_the_name_during_the_upload(
        self, call_tool: CallTool, unique: FakeUnique, *, replacing: bool, content: bytes
    ) -> None:
        _ = unique.add_folder("/A")
        if replacing:
            _ = unique.add_file("/A/a.txt", b"old")

        def another_takes_the_name() -> None:
            unique.files.clear()
            _ = unique.add_file("/A/a.txt", content)

        unique.before["POST /content/upsert"] = another_takes_the_name

        with pytest.raises(ToolError, match="Another file took the place of /A/a.txt"):
            await call_tool("write_file", path="/A/a.txt", text="new", overwrite=replacing)

        (other,) = unique.files
        assert unique.stored[other] == content

    async def test_says_when_a_replacement_was_sent_but_not_confirmed(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        file = unique.add_file("/A/a.txt", b"old")
        unique.before["PUT /upload"] = lambda: unique.failing.update({"POST /content/upsert": 500})

        with pytest.raises(ToolError, match="old content may be gone"):
            await call_tool("write_file", path="/A/a.txt", text="new", overwrite=True)

        assert list(unique.files) == [file]

    async def test_a_failed_upload_removes_no_file_another_upload_finished(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_folder("/A")
        unique.failing["PUT /upload"] = 500

        def another_finishes() -> None:
            next(iter(unique.files.values()))["byteSize"] = 12

        unique.before["PUT /upload"] = another_finishes

        with pytest.raises(ToolError):
            await call_tool("write_file", path="/A/a.txt", text="new")

        assert len(unique.files) == 1

    async def test_says_when_the_cleanup_of_another_upload_removed_the_file(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_folder("/A")
        unique.before["PUT /upload"] = lambda: unique.before.update(
            {"POST /content/info": unique.files.clear}
        )

        with pytest.raises(ToolError, match="removed right after the upload"):
            await call_tool("write_file", path="/A/a.txt", text="new")

    async def test_writes_a_new_file(self, call_tool: CallTool, unique: FakeUnique) -> None:
        _ = unique.add_folder("/A")

        written = await call_tool("write_file", path="/A/new.json", text='{"ä": 1}')

        assert unique.stored[str(written["id"])] == '{"ä": 1}'.encode()
        assert (written["path"], written["mime_type"]) == ("/A/new.json", "application/json")
        # The second call is what makes Unique take the bytes in.
        assert ["fileUrl" in call for call in unique.sent("POST", "/content/upsert")] == [
            False,
            True,
        ]

    async def test_replaces_a_file_only_when_told_to(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        file = unique.add_file("/A/note.txt", b"old")

        with pytest.raises(ToolError, match="already exists"):
            await call_tool("write_file", path="/A/note.txt", text="new")
        assert unique.stored[file] == b"old"

        written = await call_tool("write_file", path="/A/note.txt", text="new", overwrite=True)
        assert (written["id"], unique.stored[file]) == (file, b"new")

    async def test_never_overwrites_a_file_renamed_away_from_the_name(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        kept = unique.add_file("/A/final.txt", b"keep me", key="draft.txt")

        written = await call_tool("write_file", path="/A/draft.txt", text="new draft")

        assert written["id"] != kept
        assert unique.stored[kept] == b"keep me"
        assert unique.paths() == ["/A/", "/A/draft.txt", "/A/final.txt"]

    @pytest.mark.parametrize(
        ("path", "reason"), [("/top.txt", "at the root"), ("/Nope/a.txt", "no folder /Nope")]
    )
    async def test_needs_a_folder_that_exists(
        self, call_tool: CallTool, unique: FakeUnique, *, path: str, reason: str
    ) -> None:
        with pytest.raises(ToolError, match=reason):
            await call_tool("write_file", path=path, text="x")
        assert unique.files == {}

    async def test_leaves_no_empty_file_when_the_upload_fails(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_folder("/A")
        unique.failing["PUT /upload"] = 500

        with pytest.raises(ToolError, match="500"):
            await call_tool("write_file", path="/A/a.txt", text="x")

        assert unique.files == {}

    async def test_creates_missing_folders_and_returns_an_existing_one(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        made = await call_tool("mkdir", path="/A/B/C")
        again = await call_tool("mkdir", path="/A/B/C")

        assert unique.paths() == ["/A/", "/A/B/", "/A/B/C/"]
        assert made == again
        assert len(unique.sent("POST", "/folder")) == 1


class TestMoving:
    @pytest.mark.parametrize(
        ("destination", "path"),
        [("/B", "/B/a.txt"), ("/B/b.txt", "/B/b.txt"), ("/A/b.txt", "/A/b.txt")],
    )
    async def test_moves_and_renames_a_file(
        self, call_tool: CallTool, unique: FakeUnique, *, destination: str, path: str
    ) -> None:
        file = unique.add_file("/A/a.txt", b"a")
        _ = unique.add_folder("/B")

        moved = await call_tool("move", source="/A/a.txt", destination=destination)

        assert (moved["id"], moved["path"]) == (file, path)
        assert path in unique.paths()
        assert "/A/a.txt" not in unique.paths()

    async def test_moves_and_renames_a_folder_with_what_is_in_it(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_file("/A/Sub/a.txt", b"a")
        _ = unique.add_folder("/B")

        _ = await call_tool("move", source="/A/Sub", destination="/B/New")

        assert unique.paths() == ["/A/", "/B/", "/B/New/", "/B/New/a.txt"]

    async def test_says_where_a_folder_is_when_only_the_rename_failed(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        folder = unique.add_folder("/A/Sub")
        _ = unique.add_folder("/B")
        unique.failing[f"PATCH /folder/{folder}"] = 500

        with pytest.raises(ToolError, match=f"moved to /B/Sub, but .* by its id {folder}"):
            await call_tool("move", source="/A/Sub", destination="/B/New")

    @pytest.mark.parametrize(
        ("source", "destination", "reason"),
        [
            ("/A/a.txt", "/B/a.txt", "already exists"),
            ("/A/a.txt", "/B", "already exists"),
            ("/A/a.txt", "/A/a.txt", "already there"),
            ("/A", "/A/Sub/A", "into itself"),
            ("/A/Sub", "/Sub", "to the root"),
            ("/A/a.txt", "/a.txt", "at the root"),
            ("/", "/B", "root cannot be moved"),
        ],
    )
    async def test_refuses_a_move_that_would_lose_or_misplace_something(
        self, call_tool: CallTool, unique: FakeUnique, *, source: str, destination: str, reason: str
    ) -> None:
        _ = unique.add_file("/A/a.txt", b"a")
        _ = unique.add_file("/B/a.txt", b"b")
        _ = unique.add_folder("/A/Sub")
        before = unique.paths()

        with pytest.raises(ToolError, match=reason):
            await call_tool("move", source=source, destination=destination)

        assert unique.paths() == before


class TestCopying:
    async def test_copies_a_file_as_a_new_one(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        file = unique.add_file("/A/a.txt", b"a")

        copied = await call_tool("copy", source="/A/a.txt", destination="/A/b.txt")

        copy_id = cast(dict[str, str], copied["entry"])["id"]
        assert copy_id != file
        assert unique.stored[copy_id] == b"a"
        assert unique.paths() == ["/A/", "/A/a.txt", "/A/b.txt"]

    async def test_copies_a_folder_with_everything_below_it(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_file("/A/a.txt", b"a")
        _ = unique.add_file("/A/Sub/b.txt", b"b")

        copied = await call_tool("copy", source="/A", destination="/C")

        assert (copied["files"], copied["failed"]) == (2, [])
        assert {"/C/a.txt", "/C/Sub/", "/C/Sub/b.txt", "/A/Sub/b.txt"} <= set(unique.paths())

    async def test_copies_a_file_only_into_the_folder_chosen(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        file = unique.add_file("/A/a.txt", b"private")
        chosen = unique.add_folder("/B")
        unique.before[f"GET /content/{file}/file"] = lambda: _replace_folder(unique, chosen, "/B")

        with pytest.raises(ToolError, match="no longer the folder"):
            await call_tool("copy", source="/A/a.txt", destination=chosen)

        assert list(unique.files) == [file]

    @pytest.mark.parametrize("request_line", ["POST /folder", "GET /content/{file}/file"])
    async def test_copies_a_folder_only_into_the_folder_chosen(
        self, call_tool: CallTool, unique: FakeUnique, request_line: str
    ) -> None:
        file = unique.add_file("/A/a.txt", b"private")
        chosen = unique.add_folder("/B")
        unique.before[request_line.format(file=file)] = lambda: _replace_folder(
            unique, chosen, "/B"
        )

        with contextlib.suppress(ToolError):
            copied = await call_tool("copy", source="/A", destination=chosen)
            assert copied["files"] == 0

        assert list(unique.files) == [file]

    async def test_refuses_to_copy_a_folder_into_itself(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_folder("/A/Sub")

        with pytest.raises(ToolError, match="into itself"):
            await call_tool("copy", source="/A", destination="/A/Sub")


def _replace_folder(unique: FakeUnique, folder_id: str, path: str) -> None:
    unique.folders[folder_id]["name"] = "Moved away"
    _ = unique.add_folder(path)


class TestDeleting:
    async def test_deletes_a_file(self, call_tool: CallTool, unique: FakeUnique) -> None:
        _ = unique.add_file("/A/a.txt", b"a")

        _ = await call_tool("delete", path="/A/a.txt")

        assert unique.paths() == ["/A/"]

    async def test_deletes_a_full_folder_only_when_told_to(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_file("/A/B/a.txt", b"a")

        with pytest.raises(ToolError, match="not empty"):
            await call_tool("delete", path="/A/B")
        assert "/A/B/a.txt" in unique.paths()

        _ = await call_tool("delete", path="/A/B", recursive=True)
        assert unique.paths() == ["/A/"]

    async def test_never_deletes_the_root(self, call_tool: CallTool) -> None:
        with pytest.raises(ToolError, match="root cannot be deleted"):
            await call_tool("delete", path="/", recursive=True)


async def test_does_not_show_the_upstreams_own_error_text(
    call_tool: CallTool, unique: FakeUnique
) -> None:
    unique.failing["GET /folder/infos"] = 403

    with pytest.raises(ToolError, match="403 Forbidden") as error:
        await call_tool("ls")

    assert "internal detail" not in str(error.value)


class TestPages:
    @pytest.fixture(autouse=True)
    def document(self, unique: FakeUnique) -> str:
        content_id = unique.add_file("/A/q3.pdf", b"%PDF", mime_type="application/pdf")
        unique.chunks[content_id] = [
            {"text": "Intro", "order": 1, "startPage": 1, "endPage": 1},
            {"text": "Revenue", "order": 2, "startPage": 2, "endPage": 3},
            {"text": "Outlook", "order": 3, "startPage": 4, "endPage": 4},
        ]
        return content_id

    async def test_marks_the_pages_and_names_the_last(self, call_tool: CallTool) -> None:
        read = await call_tool("read_file", path="/A/q3.pdf")

        assert read["text"] == "[p.1] Intro\n[p.2-3] Revenue\n[p.4] Outlook"
        assert read["last_page"] == 4

    @pytest.mark.parametrize(
        ("pages", "text"),
        [
            ({"from_page": 3, "to_page": 3}, "[p.2-3] Revenue"),
            ({"from_page": 3}, "[p.2-3] Revenue\n[p.4] Outlook"),
            ({"to_page": 1}, "[p.1] Intro"),
        ],
    )
    async def test_reads_only_the_chosen_pages(
        self, call_tool: CallTool, pages: dict[str, int], text: str
    ) -> None:
        assert (await call_tool("read_file", path="/A/q3.pdf", **pages))["text"] == text

    async def test_says_where_the_text_ends(self, call_tool: CallTool) -> None:
        with pytest.raises(ToolError, match="last page with text is 4"):
            await call_tool("read_file", path="/A/q3.pdf", from_page=9)

    async def test_refuses_pages_the_wrong_way_round(self, call_tool: CallTool) -> None:
        with pytest.raises(ToolError, match="to_page comes before from_page"):
            await call_tool("read_file", path="/A/q3.pdf", from_page=3, to_page=2)

    async def test_says_when_a_file_has_no_pages(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        content_id = unique.add_file("/A/memo.docx", b"PK", mime_type="application/msword")
        unique.chunks[content_id] = [{"text": "Memo", "order": 1, "startPage": -1, "endPage": -1}]

        assert (await call_tool("read_file", path="/A/memo.docx"))["text"] == "Memo"
        with pytest.raises(ToolError, match="no page numbers"):
            await call_tool("read_file", path="/A/memo.docx", from_page=1)


class TestVersions:
    async def test_keeps_what_an_upload_replaces_and_restores_it(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        content_id = unique.add_file("/A/note.md", b"one")
        _ = await call_tool("write_file", path="/A/note.md", text="second", overwrite=True)

        listed = await call_tool("list_versions", path="/A/note.md")
        (old,) = cast(list[Json], listed["versions"])
        restored = await call_tool(
            "restore_version", path="/A/note.md", version_id=old["version_id"]
        )

        assert (old["number"], old["folder"], old["size_bytes"]) == (1, "/A", 3)
        assert (restored["id"], restored["size_bytes"]) == (content_id, 3)
        assert len(unique.versions[content_id]) == 2

    async def test_pages_through_the_versions(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        _ = unique.add_file("/A/note.md", b"0")
        for text in ("1", "2", "3"):
            _ = await call_tool("write_file", path="/A/note.md", text=text, overwrite=True)

        first = await call_tool("list_versions", path="/A/note.md", limit=2)
        rest = await call_tool("list_versions", path="/A/note.md", limit=2, offset=2)

        assert [version["number"] for version in cast(list[Json], first["versions"])] == [3, 2]
        assert first["next_offset"] == 2
        assert [version["number"] for version in cast(list[Json], rest["versions"])] == [1]
        assert rest["next_offset"] is None

    async def test_restores_no_version_of_another_file(
        self, call_tool: CallTool, unique: FakeUnique
    ) -> None:
        other = unique.add_file("/A/other.md", b"one")
        _ = unique.add_file("/A/note.md", b"one")
        _ = await call_tool("write_file", path="/A/other.md", text="two", overwrite=True)

        with pytest.raises(ToolError, match="has no version"):
            await call_tool(
                "restore_version", path="/A/note.md", version_id=unique.versions[other][0]["id"]
            )

        assert len(unique.versions[other]) == 1
