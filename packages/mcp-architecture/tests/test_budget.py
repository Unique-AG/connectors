import json
from pathlib import Path
from typing import cast

import pytest

from mcp_architecture.budget import BUDGET, THRESHOLDS, budget_findings, measure, record_budget

PACKAGE = "kiosk"


def write(root: Path, name: str, text: str = "") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def lines(count: int) -> str:
    return "".join(f"x{number} = {number}\n" for number in range(count))


def exports(count: int) -> str:
    names = ", ".join(f'"name_{number}"' for number in range(count))
    return f"__all__ = [{names}]\n"


@pytest.fixture
def service(tmp_path: Path) -> Path:
    write(tmp_path, "pyproject.toml", '[project]\nname = "kiosk"\n')
    for layer in ("mcp", "contexts", "upstream", "persistence", "shared", "telemetry"):
        write(tmp_path, f"src/{PACKAGE}/{layer}/__init__.py", "__all__ = []\n")
    write(tmp_path, f"src/{PACKAGE}/__init__.py")
    write(tmp_path, f"src/{PACKAGE}/contexts/prices/__init__.py", "__all__ = []\n")
    write(tmp_path, "tests/__init__.py")
    return tmp_path


def recorded(service: Path) -> dict[str, dict[str, int]]:
    return cast(dict[str, dict[str, int]], json.loads((service / BUDGET).read_text()))


def tolerate(service: Path, tolerated: dict[str, list[str]]) -> None:
    budget = cast(dict[str, object], json.loads((service / BUDGET).read_text()))
    (service / BUDGET).write_text(json.dumps({**budget, "tolerated": tolerated}))


def test_a_missing_budget_is_a_finding(service: Path) -> None:
    assert budget_findings(service, PACKAGE) == [f"{BUDGET} is missing. Run `uv run poe budget`."]


def test_a_small_mcp_records_only_its_suppression_counts(service: Path) -> None:
    record_budget(service, PACKAGE)

    assert recorded(service) == {
        "exports": {},
        "feature_lines": {},
        "module_lines": {},
        "suppressions": {"ignore_imports": 0, "noqa": 0, "pyright_ignore": 0, "type_ignore": 0},
        "tool_lines": {},
    }
    assert budget_findings(service, PACKAGE) == []


def test_a_module_over_the_default_is_recorded_and_held_to_its_recorded_size(
    service: Path,
) -> None:
    big = write(service, f"src/{PACKAGE}/contexts/prices/quotes.py", lines(450))
    record_budget(service, PACKAGE)

    assert recorded(service)["module_lines"] == {"contexts/prices/quotes.py": 450}
    assert budget_findings(service, PACKAGE) == []

    big.write_text(lines(451))
    (finding, _advice) = budget_findings(service, PACKAGE)
    assert finding == "module_lines contexts/prices/quotes.py is 451, over its budget of 450."

    big.write_text(lines(100))
    assert budget_findings(service, PACKAGE) == []


def test_a_new_module_over_the_default_fails_without_an_entry(service: Path) -> None:
    record_budget(service, PACKAGE)
    write(service, f"src/{PACKAGE}/shared/utils.py", lines(THRESHOLDS["module_lines"] + 1))

    (finding, _advice) = budget_findings(service, PACKAGE)

    assert finding == (
        f"module_lines shared/utils.py is {THRESHOLDS['module_lines'] + 1}, over its budget of "
        f"{THRESHOLDS['module_lines']}."
    )


def test_blank_lines_and_comments_are_not_counted(service: Path) -> None:
    write(
        service,
        f"src/{PACKAGE}/shared/utils.py",
        "# a comment\n\n" + lines(THRESHOLDS["module_lines"]),
    )

    assert measure(service, PACKAGE)["module_lines"]["shared/utils.py"] == 400
    record_budget(service, PACKAGE)
    assert recorded(service)["module_lines"] == {}


def test_generated_code_is_not_measured(service: Path) -> None:
    write(service, f"src/{PACKAGE}/upstream/generated/models.py", lines(900) + "# noqa\n")

    measured = measure(service, PACKAGE)

    assert "upstream/generated/models.py" not in measured["module_lines"]
    assert measured["suppressions"]["noqa"] == 0


def test_a_feature_folder_sums_its_modules(service: Path) -> None:
    for name in ("a", "b", "c"):
        write(service, f"src/{PACKAGE}/contexts/prices/{name}.py", lines(400))
    record_budget(service, PACKAGE)

    assert recorded(service)["feature_lines"] == {"contexts/prices": 1201}


def test_interface_width_counts_the_names_in_all(service: Path) -> None:
    write(service, f"src/{PACKAGE}/contexts/__init__.py", exports(31))
    write(service, f"src/{PACKAGE}/contexts/prices/__init__.py", exports(5))

    assert measure(service, PACKAGE)["exports"]["contexts/__init__.py"] == 31
    assert measure(service, PACKAGE)["exports"]["contexts/prices/__init__.py"] == 5
    record_budget(service, PACKAGE)
    assert recorded(service)["exports"] == {"contexts/__init__.py": 31}


def test_a_tool_file_is_held_to_the_tool_threshold(service: Path) -> None:
    write(service, f"src/{PACKAGE}/mcp/tools/__init__.py")
    write(service, f"src/{PACKAGE}/mcp/tools/get_quote.py", lines(151))
    write(service, f"src/{PACKAGE}/mcp/server.py", lines(151))
    record_budget(service, PACKAGE)

    assert recorded(service)["tool_lines"] == {"mcp/tools/get_quote.py": 151}
    assert recorded(service)["module_lines"] == {}


def test_suppressions_are_counted_in_comments_only(service: Path) -> None:
    write(
        service,
        f"src/{PACKAGE}/shared/utils.py",
        "a = 1  # noqa: E501\n"
        "b = 2  # pyright: ignore[reportAny]\n"
        "c = 3  # type: ignore\n"
        "d = '# noqa'\n",
    )
    write(service, "tests/test_utils.py", "e = 5  # noqa\n")
    write(
        service,
        "pyproject.toml",
        '[project]\nname = "kiosk"\n[[tool.importlinter.contracts]]\n'
        'ignore_imports = ["a -> b", "c -> d"]\n',
    )

    assert measure(service, PACKAGE)["suppressions"] == {
        "noqa": 2,
        "pyright_ignore": 1,
        "type_ignore": 1,
        "ignore_imports": 2,
    }


def test_a_new_suppression_fails_until_the_budget_is_recorded(service: Path) -> None:
    record_budget(service, PACKAGE)
    write(service, f"src/{PACKAGE}/shared/utils.py", "a = 1  # noqa: E501\n")

    (finding, advice) = budget_findings(service, PACKAGE)

    assert finding == "suppressions noqa is 1, over its budget of 0."
    assert "uv run poe budget" in advice
    record_budget(service, PACKAGE)
    assert budget_findings(service, PACKAGE) == []


@pytest.mark.parametrize(
    "path",
    [
        f"src/{PACKAGE}/contexts/prices/quotes/live/stream.py",
        f"src/{PACKAGE}/mcp/tools/get_quote/inputs/ticker.py",
    ],
    ids=["a feature in a feature", "a nested tool folder"],
)
def test_nesting_is_a_finding_until_the_budget_tolerates_it(service: Path, path: str) -> None:
    write(service, path)
    record_budget(service, PACKAGE)
    nested = str(Path(path).parent.relative_to(f"src/{PACKAGE}"))

    (finding,) = budget_findings(service, PACKAGE)
    assert nested in finding
    assert "flat" in finding

    tolerate(service, {"nested_folders": [nested]})
    assert budget_findings(service, PACKAGE) == []


def test_a_function_folder_in_a_feature_is_not_nesting(service: Path) -> None:
    write(service, f"src/{PACKAGE}/contexts/prices/get_quote/__init__.py")
    write(service, f"src/{PACKAGE}/contexts/prices/get_quote/inputs.py")
    write(service, f"src/{PACKAGE}/mcp/tools/get_quote/get_quote.py")
    record_budget(service, PACKAGE)

    assert budget_findings(service, PACKAGE) == []


@pytest.mark.parametrize(
    "comment",
    [
        "# pyright: basic",
        "# pyright: reportAny=false",
        "# ruff: noqa",
        "# ruff: noqa: E501",
        "# ruff: disable[E501]",
    ],
)
def test_a_file_level_comment_is_a_finding_until_the_budget_tolerates_it(
    service: Path, comment: str
) -> None:
    write(service, "tests/test_utils.py", f"{comment}\nx = 1\n")
    record_budget(service, PACKAGE)

    (finding,) = budget_findings(service, PACKAGE)
    assert "tests/test_utils.py" in finding

    tolerate(service, {"file_level_comments": ["tests/test_utils.py"]})
    assert budget_findings(service, PACKAGE) == []


def test_a_file_level_comment_in_the_generated_upstream_is_allowed(service: Path) -> None:
    write(service, f"src/{PACKAGE}/upstream/generated/models.py", "# ruff: noqa: E501\n")
    record_budget(service, PACKAGE)

    assert budget_findings(service, PACKAGE) == []


def test_a_line_level_ignore_is_not_a_file_level_comment(service: Path) -> None:
    write(service, "tests/test_utils.py", "x = 1  # pyright: ignore[reportAny]\n")
    record_budget(service, PACKAGE)

    assert budget_findings(service, PACKAGE) == []


def test_recording_drops_a_tolerance_the_code_no_longer_needs(service: Path) -> None:
    record_budget(service, PACKAGE)
    tolerate(service, {"nested_folders": ["contexts/prices/quotes/live"]})

    record_budget(service, PACKAGE)

    assert "tolerated" not in recorded(service)
