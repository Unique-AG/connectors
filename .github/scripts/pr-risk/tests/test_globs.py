from pr_risk.globs import matches, matching_pattern


def test_star_stays_inside_one_segment() -> None:
    assert matches("services/a/tests/x.json", "services/*/tests/x.json")
    assert not matches("services/a/b/tests/x.json", "services/*/tests/x.json")


def test_double_star_crosses_segments() -> None:
    assert matches("services/a/src/p/mcp/auth/deep/x.py", "services/*/src/*/mcp/auth/**")
    assert matches("scripts/x.sh", "**/x.sh")
    assert matches("a/b/uv.lock", "**/uv.lock")


def test_a_dot_is_literal() -> None:
    assert not matches("tool_surfaceXgeneratedXjson", "tool_surface.generated.json")


def test_matching_pattern_names_the_first_match() -> None:
    assert matching_pattern("a/b.py", ["x/**", "a/*.py", "a/**"]) == "a/*.py"
    assert matching_pattern("q", ["x"]) is None
