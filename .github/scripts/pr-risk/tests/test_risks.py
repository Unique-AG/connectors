import pytest

from pr_risk.config import load_config
from pr_risk.risks import Risk, detect_new_migration, detect_python_risks
from tests.support import PACKAGE_DIR

CONFIG = load_config()
ALL = frozenset(range(1, 100))


def kinds(path: str, source: str, added: frozenset[int] = ALL) -> list[tuple[str, int]]:
    return [(r.kind, r.line) for r in detect_python_risks(path, source, added, CONFIG)]


@pytest.mark.parametrize("module", ["httpx", "httpx2", "requests", "aiohttp"])
def test_an_http_client_import_outside_upstream_is_listed(module: str) -> None:
    path = f"{PACKAGE_DIR}/contexts/prices/load.py"
    assert kinds(path, f"import {module}\n") == [("http_client_outside_upstream", 1)]
    assert kinds(path, f"from {module}.auth import X\n") == [("http_client_outside_upstream", 1)]


def test_an_http_client_import_inside_upstream_is_not() -> None:
    assert kinds(f"{PACKAGE_DIR}/upstream/client.py", "import httpx2\n") == []


def test_sqlalchemy_outside_persistence_is_listed_and_inside_is_not() -> None:
    source = "from sqlalchemy import select\n"
    assert kinds(f"{PACKAGE_DIR}/contexts/a.py", source) == [("sql_outside_persistence", 1)]
    assert kinds(f"{PACKAGE_DIR}/persistence/store.py", source) == []


def test_a_raw_sql_string_outside_persistence_is_listed() -> None:
    source = 'QUERY = "SELECT id, name FROM filings WHERE id = 1"\n'
    assert kinds(f"{PACKAGE_DIR}/contexts/a.py", source) == [("sql_outside_persistence", 1)]


def test_a_sentence_that_starts_with_select_is_not_sql() -> None:
    assert kinds(f"{PACKAGE_DIR}/contexts/a.py", 'X = "Select a filing from the list"\n') == []


def test_a_url_literal_is_listed_with_its_line() -> None:
    source = 'x = 1\nBASE = "https://data.sec.gov/api/x"\n'
    risks = detect_python_risks(f"{PACKAGE_DIR}/upstream/a.py", source, ALL, CONFIG)
    assert risks == [
        Risk("outbound_url", f"{PACKAGE_DIR}/upstream/a.py", 2, "`https://data.sec.gov/api/x`")
    ]


def test_a_url_in_a_docstring_or_comment_is_not_listed() -> None:
    source = '"""See https://example.com/a."""\n\n# https://example.com/b\n'
    assert kinds(f"{PACKAGE_DIR}/upstream/a.py", source) == []


def test_a_url_on_an_unchanged_line_is_not_listed() -> None:
    source = 'A = "https://a.example/x"\nB = "https://b.example/y"\n'
    assert kinds(f"{PACKAGE_DIR}/upstream/a.py", source, frozenset({2})) == [("outbound_url", 2)]


def test_a_url_inside_an_f_string_is_listed() -> None:
    assert kinds(f"{PACKAGE_DIR}/upstream/a.py", 'u = f"https://x.example/{id}"\n') == [
        ("outbound_url", 1)
    ]


@pytest.mark.parametrize(
    "source",
    [
        "import subprocess\n",
        "from subprocess import run\n",
        "import os\nos.system('ls')\n",
        "import os\nos.popen('ls')\n",
    ],
)
def test_running_a_process_is_listed(source: str) -> None:
    assert {kind for kind, _ in kinds(f"{PACKAGE_DIR}/a.py", source)} == {"subprocess"}


@pytest.mark.parametrize("call", ["eval", "exec"])
def test_eval_and_exec_are_listed(call: str) -> None:
    assert kinds(f"{PACKAGE_DIR}/a.py", f"{call}('1')\n") == [("dynamic_code", 1)]


@pytest.mark.parametrize(
    "source",
    [
        "open('f', 'w')\n",
        "open('f', mode='ab')\n",
        "open('f', 'r+')\n",
        "from pathlib import Path\nPath('f').open('w')\n",
        "from pathlib import Path\nPath('f').write_text('x')\n",
        "from pathlib import Path\nPath('f').write_bytes(b'x')\n",
    ],
)
def test_writing_a_file_is_listed(source: str) -> None:
    assert ("file_write", 1) in kinds(f"{PACKAGE_DIR}/a.py", source) or (
        "file_write",
        2,
    ) in kinds(f"{PACKAGE_DIR}/a.py", source)


@pytest.mark.parametrize("source", ["open('f')\n", "open('f', 'r')\n", "Path('f').read_text()\n"])
def test_reading_a_file_is_not_listed(source: str) -> None:
    assert kinds(f"{PACKAGE_DIR}/a.py", source) == []


def test_code_risks_skip_tests_but_suppressions_do_not() -> None:
    source = "import subprocess  # noqa: S404\n"
    assert kinds("services/demo-mcp/tests/test_a.py", source) == [("new_suppression", 1)]


@pytest.mark.parametrize(
    "comment", ["# noqa", "# noqa: E501", "# pyright: ignore[reportAny]", "# pyright:ignore"]
)
def test_a_new_suppression_is_listed(comment: str) -> None:
    assert kinds(f"{PACKAGE_DIR}/a.py", f"x = 1  {comment}\n") == [("new_suppression", 1)]


def test_a_suppression_in_a_string_is_not_one() -> None:
    assert kinds(f"{PACKAGE_DIR}/a.py", 'x = "# noqa"\n') == []


def test_an_unchanged_suppression_is_not_listed() -> None:
    assert kinds(f"{PACKAGE_DIR}/a.py", "x = 1  # noqa\ny = 2\n", frozenset({2})) == []


def test_generated_code_is_not_scanned() -> None:
    assert (
        kinds(f"{PACKAGE_DIR}/upstream/generated/m.py", "import httpx\nimport subprocess\n") == []
    )


def test_a_new_settings_field_is_listed() -> None:
    source = (
        "from typing import ClassVar\n"
        "from pydantic_settings import BaseSettings\n"
        "class S(BaseSettings):\n"
        "    model_config: ClassVar[dict[str, str]] = {}\n"
        "    token: str = 'x'\n"
    )
    risks = detect_python_risks(f"{PACKAGE_DIR}/mcp/settings.py", source, frozenset({4, 5}), CONFIG)
    assert [(r.kind, r.line, r.detail) for r in risks] == [("new_setting", 5, "`S.token`")]


def test_a_settings_class_outside_a_settings_module_is_listed_by_its_base() -> None:
    source = "class S(BaseSettings):\n    token: str = 'x'\n"
    assert kinds(f"{PACKAGE_DIR}/other.py", source) == [("new_setting", 2)]


def test_a_new_metric_name_is_listed() -> None:
    source = 'from m import NS\nREQ = NS.counter("requests_total", "help", [])\n'
    risks = detect_python_risks(f"{PACKAGE_DIR}/telemetry/metrics.py", source, ALL, CONFIG)
    assert [(r.kind, r.detail) for r in risks] == [("new_metric", "metric `requests_total`")]


def test_a_new_migration_is_a_file_added_under_migrations() -> None:
    path = f"{PACKAGE_DIR}/persistence/migrations/versions/0002_a.py"
    assert [r.kind for r in detect_new_migration(path, "A")] == ["new_migration"]
    assert detect_new_migration(path, "M") == []
    assert detect_new_migration(f"{PACKAGE_DIR}/persistence/migrations/env.py", "A") == []


def test_a_file_that_does_not_parse_is_listed() -> None:
    assert kinds(f"{PACKAGE_DIR}/a.py", "def (:\n") == [("unparseable", 1)]
