import pytest
from pydantic import TypeAdapter

from mcp_architecture.surface_version import (
    Change,
    Json,
    Level,
    Version,
    classify,
    describe,
    needed_version,
    parse_version,
)

Obj = dict[str, object]
_JSON = TypeAdapter(Json)


def tool(name: str = "get_case", **fields: object) -> Json:
    base: Obj = {
        "name": name,
        "description": "Read a case.",
        "inputSchema": {
            "type": "object",
            "properties": {"case_id": {"type": "string", "description": "An id."}},
            "required": ["case_id"],
        },
    }
    return _JSON.validate_python({**base, **fields})


def surface(
    *tools: Json,
    instructions: str | None = None,
    resources: list[Obj] | None = None,
    templates: list[Obj] | None = None,
    prompts: list[Obj] | None = None,
) -> Json:
    return _JSON.validate_python(
        {
            "surface-version": "1.0.0",
            **({"instructions": instructions} if instructions else {}),
            "tools": list(tools),
            "resources": resources or [],
            "resourceTemplates": templates or [],
            "prompts": prompts or [],
        }
    )


def with_input(properties: Obj, required: list[str] | None = None) -> Json:
    return tool(
        inputSchema={"type": "object", "properties": properties, "required": required or []}
    )


def with_output(properties: Obj) -> Json:
    return tool(outputSchema={"type": "object", "properties": properties})


def levels(before: Json, after: Json) -> set[Level]:
    return {change.level for change in classify(before, after)}


def reasons(before: Json, after: Json) -> list[str]:
    return [change.reason for change in classify(before, after)]


def test_an_unchanged_surface_needs_nothing() -> None:
    assert classify(surface(tool()), surface(tool())) == []


def test_a_removed_tool_is_major() -> None:
    assert classify(surface(tool(), tool("list_cases")), surface(tool())) == [
        Change(level=Level.MAJOR, reason="tool `list_cases` removed or renamed")
    ]


def test_a_renamed_tool_is_major() -> None:
    assert Level.MAJOR in levels(surface(tool("get_case")), surface(tool("fetch_case")))


def test_a_new_tool_is_minor() -> None:
    assert classify(surface(tool()), surface(tool(), tool("list_cases"))) == [
        Change(level=Level.MINOR, reason="tool `list_cases` added")
    ]


def test_a_changed_tool_description_is_minor() -> None:
    assert classify(surface(tool()), surface(tool(description="Fetch a case."))) == [
        Change(level=Level.MINOR, reason="tool `get_case`: description changed")
    ]


def test_changed_instructions_are_minor() -> None:
    assert classify(surface(instructions="Be brief."), surface(instructions="Be kind.")) == [
        Change(level=Level.MINOR, reason="the server instructions changed")
    ]


def test_added_instructions_are_minor() -> None:
    assert levels(surface(), surface(instructions="Be brief.")) == {Level.MINOR}


def test_a_changed_annotation_is_minor() -> None:
    before = surface(tool(annotations={"readOnlyHint": True}))
    after = surface(tool(annotations={"readOnlyHint": False}))

    assert classify(before, after) == [
        Change(level=Level.MINOR, reason="tool `get_case`: annotations changed")
    ]


def test_a_removed_parameter_is_major() -> None:
    before = surface(with_input({"a": {"type": "string"}, "b": {"type": "string"}}))
    after = surface(with_input({"a": {"type": "string"}}))

    assert classify(before, after) == [
        Change(level=Level.MAJOR, reason="tool `get_case`: parameter `b` removed or renamed")
    ]


def test_a_renamed_parameter_is_major() -> None:
    before = surface(with_input({"a": {"type": "string"}}))
    after = surface(with_input({"b": {"type": "string"}}))

    assert Level.MAJOR in levels(before, after)


def test_a_new_required_parameter_is_major() -> None:
    before = surface(with_input({"a": {"type": "string"}}, ["a"]))
    after = surface(with_input({"a": {"type": "string"}, "b": {"type": "string"}}, ["a", "b"]))

    assert classify(before, after) == [
        Change(level=Level.MAJOR, reason="tool `get_case`: parameter `b` is new and required")
    ]


def test_an_optional_parameter_made_required_is_major() -> None:
    before = surface(with_input({"a": {"type": "string"}}))
    after = surface(with_input({"a": {"type": "string"}}, ["a"]))

    assert classify(before, after) == [
        Change(level=Level.MAJOR, reason="tool `get_case`: parameter `a` became required")
    ]


def test_a_new_optional_parameter_is_minor() -> None:
    before = surface(with_input({"a": {"type": "string"}}))
    after = surface(with_input({"a": {"type": "string"}, "b": {"type": "string"}}))

    assert classify(before, after) == [
        Change(level=Level.MINOR, reason="tool `get_case`: parameter `b` added")
    ]


def test_a_required_parameter_made_optional_is_minor() -> None:
    before = surface(with_input({"a": {"type": "string"}}, ["a"]))
    after = surface(with_input({"a": {"type": "string"}}))

    assert levels(before, after) == {Level.MINOR}


def test_a_narrowed_type_is_major() -> None:
    before = surface(with_input({"a": {"anyOf": [{"type": "string"}, {"type": "null"}]}}))
    after = surface(with_input({"a": {"type": "string"}}))

    assert "tool `get_case`: parameter `a`: type narrowed, no longer null" in reasons(before, after)


def test_a_widened_type_is_minor() -> None:
    before = surface(with_input({"a": {"type": "integer"}}))
    after = surface(with_input({"a": {"type": "number"}}))

    assert levels(before, after) == {Level.MINOR}


def test_a_narrowed_enum_is_major() -> None:
    before = surface(with_input({"a": {"type": "string", "enum": ["x", "y"]}}))
    after = surface(with_input({"a": {"type": "string", "enum": ["x"]}}))

    assert classify(before, after) == [
        Change(
            level=Level.MAJOR,
            reason='tool `get_case`: parameter `a`: enum narrowed, values "y" removed',
        )
    ]


def test_a_widened_enum_is_minor() -> None:
    before = surface(with_input({"a": {"type": "string", "enum": ["x"]}}))
    after = surface(with_input({"a": {"type": "string", "enum": ["x", "y"]}}))

    assert levels(before, after) == {Level.MINOR}


def test_an_enum_added_to_a_free_parameter_is_major() -> None:
    before = surface(with_input({"a": {"type": "string"}}))
    after = surface(with_input({"a": {"type": "string", "enum": ["x"]}}))

    assert levels(before, after) == {Level.MAJOR}


@pytest.mark.parametrize(
    ("before", "after", "level"),
    [
        ({"maxLength": 100}, {"maxLength": 50}, Level.MAJOR),
        ({}, {"maxLength": 50}, Level.MAJOR),
        ({"minLength": 1}, {"minLength": 3}, Level.MAJOR),
        ({"maxLength": 50}, {"maxLength": 100}, Level.MINOR),
        ({"maxLength": 50}, {}, Level.MINOR),
    ],
)
def test_a_tightened_bound_is_major_and_a_relaxed_one_minor(
    before: Obj, after: Obj, level: Level
) -> None:
    old = surface(with_input({"a": {"type": "string", **before}}))
    new = surface(with_input({"a": {"type": "string", **after}}))

    assert levels(old, new) == {level}


def test_a_changed_parameter_description_is_minor() -> None:
    before = surface(with_input({"a": {"type": "string", "description": "One."}}))
    after = surface(with_input({"a": {"type": "string", "description": "Two."}}))

    assert classify(before, after) == [
        Change(level=Level.MINOR, reason="tool `get_case`: parameter `a`: description changed")
    ]


def test_a_nested_parameter_is_classified_at_its_path() -> None:
    nested = {"type": "object", "properties": {"x": {"type": "string"}, "y": {"type": "string"}}}
    smaller = {"type": "object", "properties": {"x": {"type": "string"}}}

    assert reasons(surface(with_input({"a": nested})), surface(with_input({"a": smaller}))) == [
        "tool `get_case`: parameter `a.y` removed or renamed"
    ]


def test_a_parameter_inside_a_model_definition_is_classified() -> None:
    def with_model(fields: Obj) -> Json:
        return tool(
            inputSchema={
                "type": "object",
                "properties": {"a": {"$ref": "#/$defs/Order"}},
                "$defs": {"Order": {"type": "object", "properties": fields}},
            }
        )

    before = surface(with_model({"sku": {"type": "string"}}))
    after = surface(with_model({}))

    assert reasons(before, after) == ["tool `get_case`: parameter `Order.sku` removed or renamed"]


def test_a_removed_output_field_is_major() -> None:
    before = surface(with_output({"a": {"type": "string"}, "b": {"type": "string"}}))
    after = surface(with_output({"a": {"type": "string"}}))

    assert classify(before, after) == [
        Change(level=Level.MAJOR, reason="tool `get_case`: output field `b` removed or renamed")
    ]


def test_a_new_output_field_is_minor() -> None:
    before = surface(with_output({"a": {"type": "string"}}))
    after = surface(with_output({"a": {"type": "string"}, "b": {"type": "string"}}))

    assert classify(before, after) == [
        Change(level=Level.MINOR, reason="tool `get_case`: output field `b` added")
    ]


def test_a_dropped_output_is_major_and_a_new_one_minor() -> None:
    with_none = surface(tool())
    with_some = surface(with_output({"a": {"type": "string"}}))

    assert levels(with_some, with_none) == {Level.MAJOR}
    assert levels(with_none, with_some) == {Level.MINOR}


def test_a_removed_resource_is_major_and_a_new_one_minor() -> None:
    readme: Obj = {"name": "readme", "uri": "doc://readme", "mimeType": "text/plain"}

    assert classify(surface(resources=[readme]), surface()) == [
        Change(level=Level.MAJOR, reason="resource `doc://readme` removed or renamed")
    ]
    assert classify(surface(), surface(resources=[readme])) == [
        Change(level=Level.MINOR, reason="resource `doc://readme` added")
    ]


@pytest.mark.parametrize("field", ["description", "mimeType", "sha256"])
def test_a_changed_resource_field_is_minor(field: str) -> None:
    before = surface(resources=[{"uri": "skill://a/SKILL.md", field: "one"}])
    after = surface(resources=[{"uri": "skill://a/SKILL.md", field: "two"}])

    assert classify(before, after) == [
        Change(level=Level.MINOR, reason=f"resource `skill://a/SKILL.md`: {field} changed")
    ]


def test_a_resource_template_is_keyed_by_its_uri_template() -> None:
    template: Obj = {"name": "case", "uriTemplate": "case://{id}"}

    assert levels(surface(templates=[template]), surface()) == {Level.MAJOR}
    assert levels(surface(), surface(templates=[template])) == {Level.MINOR}


def test_a_removed_prompt_is_major_and_a_new_one_minor() -> None:
    prompt: Obj = {"name": "summarise"}

    assert levels(surface(prompts=[prompt]), surface()) == {Level.MAJOR}
    assert levels(surface(), surface(prompts=[prompt])) == {Level.MINOR}


def test_a_changed_prompt_description_is_minor() -> None:
    before = surface(prompts=[{"name": "summarise", "description": "One."}])
    after = surface(prompts=[{"name": "summarise", "description": "Two."}])

    assert levels(before, after) == {Level.MINOR}


@pytest.mark.parametrize(
    ("before", "after", "level"),
    [
        ([], [{"name": "q", "required": True}], Level.MAJOR),
        ([], [{"name": "q", "required": False}], Level.MINOR),
        ([{"name": "q", "required": True}], [], Level.MAJOR),
        ([{"name": "q", "required": False}], [{"name": "q", "required": True}], Level.MAJOR),
        ([{"name": "q", "required": True}], [{"name": "q", "required": False}], Level.MINOR),
        (
            [{"name": "q", "description": "One."}],
            [{"name": "q", "description": "Two."}],
            Level.MINOR,
        ),
    ],
    ids=[
        "new required argument",
        "new optional argument",
        "removed argument",
        "argument made required",
        "argument made optional",
        "argument description",
    ],
)
def test_prompt_arguments_are_classified(before: list[Obj], after: list[Obj], level: Level) -> None:
    old = surface(prompts=[{"name": "summarise", "arguments": before}])
    new = surface(prompts=[{"name": "summarise", "arguments": after}])

    assert levels(old, new) == {level}


def test_a_major_change_beside_a_minor_one_needs_a_major_version() -> None:
    changes = classify(surface(tool(), tool("list_cases")), surface(tool(description="New.")))

    assert needed_version(Version(1, 4, 2), changes) == Version(2, 0, 0)


def test_a_minor_change_needs_a_minor_version() -> None:
    changes = classify(surface(tool()), surface(tool(description="New.")))

    assert needed_version(Version(1, 4, 2), changes) == Version(1, 5, 0)


def test_no_change_needs_the_recorded_version() -> None:
    assert needed_version(Version(1, 4, 2), []) == Version(1, 4, 2)


def test_describe_lists_major_changes_first() -> None:
    changes = [
        Change(level=Level.MINOR, reason="a"),
        Change(level=Level.MAJOR, reason="b"),
    ]

    assert describe(changes) == "- major: b\n- minor: a"


@pytest.mark.parametrize("text", ["1.0", "v1.0.0", "1.0.0-rc1", "01.0.0", "", 1, None])
def test_a_version_that_is_not_plain_semver_is_not_parsed(text: object) -> None:
    assert parse_version(text) is None


def test_a_semver_is_parsed_and_compared_numerically() -> None:
    assert parse_version("1.10.0") == Version(1, 10, 0)
    assert Version(1, 10, 0) > Version(1, 9, 9)
