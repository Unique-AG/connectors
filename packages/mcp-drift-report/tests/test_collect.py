from datetime import UTC, datetime
from pathlib import Path

from mcp_architecture.budget import BUDGET

from mcp_drift_report.collect import collect
from tests.conftest import add_service, commit, git, write

NOW = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)


def test_measures_a_service_whether_or_not_it_is_above_budget(repo: Path) -> None:
    service = add_service(repo, "kiosk-mcp")
    write(service, "src/kiosk_mcp/contexts/prices/__init__.py", "__all__ = ['a']\n")
    write(service, "src/kiosk_mcp/contexts/prices/big.py", "x = 1\n" * 10)
    write(service, "src/kiosk_mcp/shared/utils.py", "y = 1  # noqa: E501\n")
    commit(repo, "service")

    measurements = collect(repo, NOW).services["kiosk-mcp"].measurements

    assert measurements["module_lines"]["contexts/prices/big.py"] == 10
    assert measurements["feature_lines"]["contexts/prices"] == 11
    assert measurements["exports"]["contexts/prices/__init__.py"] == 1
    assert measurements["suppressions"]["noqa"] == 1


def test_records_the_budget_the_service_committed(repo: Path) -> None:
    service = add_service(repo, "kiosk-mcp")
    write(
        service,
        BUDGET.as_posix(),
        '{"suppressions": {"noqa": 3}, "tolerated": {"nested_folders": []}}',
    )
    commit(repo, "service")

    assert collect(repo, NOW).services["kiosk-mcp"].budget == {"suppressions": {"noqa": 3}}


def test_counts_the_scaffold_commits_since_each_stamp(repo: Path) -> None:
    stamp = git(repo, "rev-parse", "HEAD")
    add_service(repo, "kiosk-mcp", stamp=stamp)
    commit(repo, "service")
    write(repo, "packages/mcp-scaffold/a.py", "a = 2\n")
    commit(repo, "scaffold v2")
    write(repo, "packages/mcp-scaffold/b.py", "b = 1\n")
    commit(repo, "scaffold v3")
    write(repo, "packages/other/c.py", "c = 1\n")
    commit(repo, "unrelated")

    scaffold = collect(repo, NOW).services["kiosk-mcp"].scaffold

    assert scaffold is not None
    assert scaffold.stamps[stamp].ahead == 2
    assert scaffold.stamps[stamp].files == 1
    assert scaffold.oldest_ahead == 2


def test_a_service_without_a_stamp_is_not_covered(repo: Path) -> None:
    add_service(repo, "kiosk-mcp")
    commit(repo, "service")

    assert collect(repo, NOW).services["kiosk-mcp"].scaffold is None


def test_a_stamp_from_a_commit_the_clone_lacks_is_unknown(repo: Path) -> None:
    add_service(repo, "kiosk-mcp", stamp="deadbeefdead")
    commit(repo, "service")

    scaffold = collect(repo, NOW).services["kiosk-mcp"].scaffold

    assert scaffold is not None
    assert scaffold.stamps["deadbeefdead"].ahead is None


def test_a_service_that_cannot_be_measured_is_listed_with_its_error(repo: Path) -> None:
    write(repo, "services/broken/pyproject.toml", "[tool]\n")
    commit(repo, "broken")

    service = collect(repo, NOW).services["broken"]

    assert service.error is not None
    assert service.measurements == {}
