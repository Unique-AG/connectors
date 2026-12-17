from pr_risk.pyproject_risks import detect_pyproject_risks
from tests.support import PYPROJECT

BASE = """[project]
dependencies = [
    "httpx2>=1",
]

[dependency-groups]
dev = ["pytest==9"]

[[tool.importlinter.contracts]]
name = "a"
type = "forbidden"
ignore_imports = ["a.b -> c.d"]
"""


def test_a_new_dependency_is_listed_with_its_line() -> None:
    head = BASE.replace('    "httpx2>=1",\n', '    "httpx2>=1",\n    "Some_Lib>=2",\n')
    risks = detect_pyproject_risks(PYPROJECT, head, BASE)
    assert [(r.kind, r.line, r.detail) for r in risks] == [("new_dependency", 4, "`Some_Lib>=2`")]


def test_a_bumped_dependency_is_not_new() -> None:
    assert detect_pyproject_risks(PYPROJECT, BASE.replace("httpx2>=1", "httpx2>=2"), BASE) == []


def test_a_new_dev_dependency_is_listed() -> None:
    head = BASE.replace('dev = ["pytest==9"]', 'dev = ["pytest==9", "respx"]')
    assert [r.detail for r in detect_pyproject_risks(PYPROJECT, head, BASE)] == ["`respx`"]


def test_a_new_ignore_imports_entry_is_listed() -> None:
    head = BASE.replace('["a.b -> c.d"]', '["a.b -> c.d", "e.f -> g.h"]')
    risks = detect_pyproject_risks(PYPROJECT, head, BASE)
    assert [(r.kind, r.detail) for r in risks] == [("new_ignore_imports", "`e.f -> g.h`")]


def test_a_new_pyproject_lists_every_dependency() -> None:
    assert len(detect_pyproject_risks(PYPROJECT, BASE, None)) == 3


def test_a_deleted_pyproject_lists_nothing() -> None:
    assert detect_pyproject_risks(PYPROJECT, None, BASE) == []
