import pytest

from pr_risk.config import load_config
from pr_risk.tiers import classify
from tests.support import PACKAGE_DIR, PYPROJECT, SERVICE, FakeRevisions, changed, python_service

CONFIG = load_config()


@pytest.mark.parametrize(
    ("path", "tier"),
    [
        (f"{SERVICE}/tests/tool_surface.generated.json", "read"),
        (f"{SERVICE}/tests/surface.generated.json", "read"),
        (f"{SERVICE}/tests/settings_surface.generated.json", "read"),
        (f"{SERVICE}/tests/architecture_budget.generated.json", "read"),
        (f"{PACKAGE_DIR}/mcp/auth/zitadel.py", "read"),
        (f"{PACKAGE_DIR}/persistence/migrations/versions/0002.py", "read"),
        (f"{PACKAGE_DIR}/mcp/settings.py", "read"),
        (f"{PACKAGE_DIR}/upstream/settings.py", "read"),
        (f"{SERVICE}/deploy/helm-charts/demo-mcp/values.yaml", "read"),
        ("packages/mcp-auth/src/mcp_auth/x.py", "read"),
        (".github/workflows/ci.yaml", "read"),
        ("scripts/check-python-service.sh", "read"),
        (f"{PACKAGE_DIR}/contexts/__init__.py", "skim"),
        (f"{PACKAGE_DIR}/contexts/prices/__init__.py", "skim"),
        (f"{PACKAGE_DIR}/upstream/client.py", "skim"),
        (f"{PACKAGE_DIR}/mcp/server.py", "skim"),
        (f"{PACKAGE_DIR}/contexts/prices/loader.py", "trust CI"),
        (f"{SERVICE}/tests/test_x.py", "trust CI"),
        (f"{PACKAGE_DIR}/upstream/generated/models.py", "trust CI"),
        (f"{SERVICE}/uv.lock", "trust CI"),
        ("docs/readme.md", "trust CI"),
    ],
)
def test_a_path_lands_in_its_tier(path: str, tier: str) -> None:
    assert classify(changed(path), CONFIG, python_service()).tier == tier


def test_service_rules_skip_a_folder_without_a_pyproject() -> None:
    path = "services/typescript-svc/src/mcp/auth/x.ts"
    assert classify(changed(path), CONFIG, FakeRevisions()).tier == "trust CI"


def test_a_critical_marker_in_the_header_makes_a_file_read() -> None:
    path = f"{PACKAGE_DIR}/contexts/prices/loader.py"
    revisions = python_service()
    revisions.head_files[path] = '"""Doc."""\n# review: critical\nx = 1\n'
    result = classify(changed(path), CONFIG, revisions)
    assert (result.tier, result.reason) == ("read", "marked `# review: critical`")


def test_a_marker_past_the_header_does_not_count() -> None:
    path = f"{PACKAGE_DIR}/contexts/prices/loader.py"
    revisions = python_service()
    revisions.head_files[path] = "x = 1\n" * 30 + "# review: critical\n"
    assert classify(changed(path), CONFIG, revisions).tier == "trust CI"


def test_a_removed_marker_still_makes_the_file_read() -> None:
    path = f"{PACKAGE_DIR}/contexts/prices/loader.py"
    revisions = python_service()
    revisions.head_files[path] = "x = 1\n"
    revisions.base_files[path] = "# review: critical\nx = 1\n"
    assert classify(changed(path), CONFIG, revisions).tier == "read"


def test_pyproject_is_read_when_a_watched_table_changes() -> None:
    revisions = python_service()
    revisions.base_files[PYPROJECT] = "[tool.ruff]\nline-length = 100\n"
    revisions.head_files[PYPROJECT] = "[tool.ruff]\nline-length = 120\n"
    result = classify(changed(PYPROJECT), CONFIG, revisions)
    assert (result.tier, result.reason) == ("read", "changes `[tool.ruff]`")


def test_pyproject_is_trusted_when_only_a_dependency_changes() -> None:
    revisions = python_service()
    revisions.base_files[PYPROJECT] = "[project]\ndependencies = []\n[tool.ruff]\nx = 1\n"
    revisions.head_files[PYPROJECT] = "[project]\ndependencies = ['a']\n[tool.ruff]\nx = 1\n"
    assert classify(changed(PYPROJECT), CONFIG, revisions).tier == "trust CI"
