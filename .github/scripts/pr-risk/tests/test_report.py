from pr_risk.analysis import analyze
from pr_risk.config import load_config
from pr_risk.report import MARKER, render
from tests.support import PACKAGE_DIR, PYPROJECT, SERVICE, changed, python_service

CONFIG = load_config()
SURFACE = f"{SERVICE}/tests/tool_surface.generated.json"


def test_a_pull_request_of_tests_is_low_and_asks_for_no_read() -> None:
    analysis = analyze([changed(f"{SERVICE}/tests/test_a.py")], CONFIG, python_service())
    body = render(analysis, CONFIG)
    assert analysis.tier == "low"
    assert "## Review risk: LOW" in body
    assert "No file in this pull request needs a read" in body


def test_a_read_file_makes_the_tier_medium() -> None:
    analysis = analyze([changed(f"{PACKAGE_DIR}/mcp/auth/zitadel.py")], CONFIG, python_service())
    assert analysis.tier == "medium"


def test_a_high_risk_raises_the_tier_over_the_floor() -> None:
    revisions = python_service()
    path = f"{PACKAGE_DIR}/contexts/a.py"
    revisions.head_files[path] = "import subprocess\n"
    assert analyze([changed(path)], CONFIG, revisions).tier == "high"


def test_a_medium_risk_alone_gives_medium() -> None:
    revisions = python_service()
    path = f"{PACKAGE_DIR}/contexts/a.py"
    revisions.head_files[path] = "open('f', 'w')\n"
    assert analyze([changed(path)], CONFIG, revisions).tier == "medium"


def test_the_comment_leads_with_the_tier_then_files_then_risks_then_descriptions() -> None:
    revisions = python_service()
    old = '[{"description": "Old text.", "name": "a"}]'
    new = '[{"description": "New text.", "name": "a"}]'
    revisions.base_files[SURFACE], revisions.head_files[SURFACE] = old, new
    path = f"{PACKAGE_DIR}/contexts/a.py"
    revisions.head_files[path] = "import requests\n"
    analysis = analyze([changed(SURFACE), changed(path)], CONFIG, revisions)
    body = render(analysis, CONFIG, repo="o/r", head="abc")
    order = [
        body.index(MARKER),
        body.index("## Review risk: HIGH"),
        body.index("### Read these files (1)"),
        body.index("### Risks"),
        body.index("### Changed descriptions"),
    ]
    assert order == sorted(order)
    assert "[`" + path + ":1`](https://github.com/o/r/blob/abc/" + path + "#L1)" in body
    assert "<del>Old</del> <ins>New</ins> text." in body


def test_lock_and_generated_lines_do_not_count_towards_the_split_warning() -> None:
    revisions = python_service()
    files = [
        changed(f"{PACKAGE_DIR}/mcp/auth/zitadel.py"),
        changed(f"{SERVICE}/uv.lock", added=900),
        changed(f"{PACKAGE_DIR}/upstream/generated/m.py", added=900),
    ]
    assert not analyze(files, CONFIG, revisions).split_warning


def test_read_files_with_more_than_400_trust_ci_lines_warn() -> None:
    files = [
        changed(f"{PACKAGE_DIR}/mcp/auth/zitadel.py"),
        changed(f"{PACKAGE_DIR}/contexts/a.py", added=300, deleted=101),
    ]
    analysis = analyze(files, CONFIG, python_service())
    assert analysis.split_warning
    assert "> [!WARNING]" in render(analysis, CONFIG)


def test_exactly_400_trust_ci_lines_do_not_warn() -> None:
    files = [
        changed(f"{PACKAGE_DIR}/mcp/auth/zitadel.py"),
        changed(f"{PACKAGE_DIR}/contexts/a.py", added=400),
    ]
    assert not analyze(files, CONFIG, python_service()).split_warning


def test_a_lot_of_trust_ci_code_alone_does_not_warn() -> None:
    files = [changed(f"{PACKAGE_DIR}/contexts/a.py", added=900)]
    assert not analyze(files, CONFIG, python_service()).split_warning


def test_a_comment_over_the_limit_is_cut() -> None:
    files = [changed(f"{PACKAGE_DIR}/mcp/auth/f{n}.py", added=1) for n in range(5)]
    body = render(analyze(files, CONFIG, python_service()), CONFIG)
    assert len(body) < 60_000
    revisions = python_service()
    revisions.head_files[PYPROJECT] = "[project]\n"
    long = "\n".join(f"{'word ' * 200}" for _ in range(300))
    path = f"{SERVICE}/tests/tool_surface.generated.json"
    revisions.head_files[path] = '[{"name": "a", "description": "' + long.replace("\n", " ") + '"}]'
    cut = render(analyze([changed(path)], CONFIG, revisions), CONFIG)
    assert len(cut) < 61_000
    assert "cut to fit a comment" in cut
