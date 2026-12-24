import json
from collections.abc import Mapping

from pr_risk.surface import description_changes, tool_risks, word_diff

PATH = "services/demo-mcp/tests/tool_surface.generated.json"


def snapshot(*tools: dict[str, object]) -> str:
    return json.dumps(list(tools), indent=2)


def tool(
    name: str,
    description: str = "d",
    read_only: bool | None = True,
    input_schema: Mapping[str, object] | None = None,
) -> dict[str, object]:
    annotations = {} if read_only is None else {"readOnlyHint": read_only}
    return {
        "annotations": annotations,
        "description": description,
        "name": name,
        "inputSchema": input_schema or {},
    }


def test_word_diff_marks_only_the_words_that_changed() -> None:
    assert word_diff("Find a filer by name", "Find a filer by ticker") == (
        "Find a filer by <del>name</del> <ins>ticker</ins>"
    )


def test_word_diff_escapes_html() -> None:
    assert word_diff("a", "<b>") == "<del>a</del> <ins>&lt;b&gt;</ins>"


def test_a_changed_description_names_its_tool_and_field() -> None:
    schema = {"properties": {"q": {"description": "A query."}}}
    base = snapshot(tool("find", "Old words.", input_schema=schema))
    new_schema = {"properties": {"q": {"description": "A better query."}}}
    head = snapshot(tool("find", "New words.", input_schema=new_schema))
    changes = description_changes(PATH, head, base)
    assert [(c.where, c.old, c.new) for c in changes] == [
        ("[find].description", "Old words.", "New words."),
        ("[find].inputSchema.properties.q.description", "A query.", "A better query."),
    ]


def test_an_unchanged_description_is_not_listed() -> None:
    assert description_changes(PATH, snapshot(tool("a")), snapshot(tool("a"))) == []


def test_an_added_and_a_removed_tool_show_their_descriptions() -> None:
    changes = description_changes(PATH, snapshot(tool("new", "N.")), snapshot(tool("gone", "G.")))
    assert [(c.where, c.old, c.new) for c in changes] == [
        ("[new].description", None, "N."),
        ("[gone].description", "G.", None),
    ]


def test_a_snapshot_that_wraps_its_tools_is_read() -> None:
    head = json.dumps({"version": 2, "tools": [tool("a", "New.")]})
    base = json.dumps({"version": 1, "tools": [tool("a", "Old.")]})
    assert len(description_changes(PATH, head, base)) == 1


def test_a_tool_added_removed_or_made_writable_is_listed() -> None:
    base = snapshot(tool("keep"), tool("gone"), tool("flip"))
    head = snapshot(tool("keep"), tool("flip", read_only=False), tool("fresh", read_only=False))
    risks = tool_risks(PATH, head, base)
    assert sorted((r.kind, r.detail.split(" ")[0]) for r in risks) == [
        ("tool_added", "`fresh`"),
        ("tool_not_read_only", "`flip`"),
        ("tool_not_read_only", "`fresh`"),
        ("tool_removed", "`gone`"),
    ]


def test_a_tool_that_was_already_writable_is_not_listed_again() -> None:
    both = snapshot(tool("w", read_only=False))
    assert tool_risks(PATH, both, both) == []


def test_a_tool_risk_points_at_the_tool_name_line() -> None:
    head = snapshot(tool("a"), tool("b", read_only=False))
    line = next(
        r.line for r in tool_risks(PATH, head, snapshot(tool("a"))) if r.kind == "tool_added"
    )
    assert head.splitlines()[line - 1].strip().rstrip(",") == '"name": "b"'


def test_an_unreadable_snapshot_lists_nothing() -> None:
    assert tool_risks(PATH, "not json", None) == []
    assert description_changes(PATH, "not json", None) == []
