import json
from pathlib import Path

import pytest

from mcp_drift_report.cli import main
from mcp_drift_report.models import Snapshot
from tests.conftest import add_service, commit, write


@pytest.fixture
def service_repo(repo: Path) -> Path:
    add_service(repo, "kiosk-mcp")
    commit(repo, "service")
    return repo


def run(root: Path, *args: str) -> str:
    report = root / "report.md"
    main(["--root", str(root), "--no-pull-requests", "--report", str(report), *args])
    return report.read_text()


def test_the_first_run_is_a_baseline_with_the_current_numbers(service_repo: Path) -> None:
    report = run(service_repo, "--snapshot", str(service_repo / "snapshot.json"))

    assert "this run is the baseline" in report
    assert "| kiosk-mcp |" in report
    assert "not covered" in report
    assert Snapshot.model_validate_json((service_repo / "snapshot.json").read_text()).services


def test_a_missing_previous_file_is_a_baseline(service_repo: Path) -> None:
    report = run(service_repo, "--previous", str(service_repo / "nowhere.json"))

    assert "this run is the baseline" in report


@pytest.mark.parametrize("text", ["not json", json.dumps({"version": 99})])
def test_an_unreadable_previous_file_is_a_baseline(service_repo: Path, text: str) -> None:
    previous = write(service_repo, "previous.json", text)

    assert "format this version cannot read" in run(service_repo, "--previous", str(previous))


def test_a_day_when_nothing_moved_is_one_line(service_repo: Path) -> None:
    snapshot = service_repo / "snapshot.json"
    run(service_repo, "--snapshot", str(snapshot))

    report = run(service_repo, "--previous", str(snapshot))

    assert len(report.splitlines()) == 1
    assert report.startswith("Nothing moved in 1 MCPs")


def test_a_day_when_something_moved_lists_it_by_service(service_repo: Path) -> None:
    snapshot = service_repo / "snapshot.json"
    run(service_repo, "--snapshot", str(snapshot))
    write(service_repo, "services/kiosk-mcp/src/kiosk_mcp/shared/x.py", "y = 1  # noqa: E501\n")

    report = run(service_repo, "--previous", str(snapshot))

    assert "### kiosk-mcp" in report
    assert "**new suppression**: `noqa` none → 1" not in report
    assert "**new suppression**: `noqa` 0 → 1" in report


def test_candidates_are_listed_on_a_busy_day_and_named_on_a_quiet_one(service_repo: Path) -> None:
    pulls = write(
        service_repo,
        "pulls.json",
        json.dumps(
            [
                {
                    "number": 7,
                    "title": "Tidy prices",
                    "url": "https://github.com/o/r/pull/7",
                    "author": {"login": "a", "is_bot": False},
                    "files": [
                        {
                            "path": "services/kiosk-mcp/src/kiosk_mcp/contexts/p/a.py",
                            "additions": 3,
                            "deletions": 1,
                        }
                    ],
                }
            ]
        ),
    )
    snapshot = service_repo / "snapshot.json"
    main(["--root", str(service_repo), "--no-pull-requests", "--snapshot", str(snapshot)])

    report = service_repo / "report.md"
    main(
        [
            "--root",
            str(service_repo),
            "--previous",
            str(snapshot),
            "--pull-requests",
            str(pulls),
            "--report",
            str(report),
        ]
    )

    assert report.read_text().splitlines() == [
        "Nothing moved in 1 MCPs since "
        + Snapshot.model_validate_json(snapshot.read_text()).generated_at[:10]
        + " (no growth, no new suppression, no raised budget). Spot-audit candidates: #7."
    ]
