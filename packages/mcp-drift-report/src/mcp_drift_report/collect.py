import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from mcp_architecture.budget import BUDGET, THRESHOLDS, measure, package_name

from mcp_drift_report import git
from mcp_drift_report.models import Numbers, Scaffold, ServiceSnapshot, Snapshot, Stamp

SCAFFOLD_FOLDER = "packages/mcp-scaffold"
STAMP = re.compile(r"mcp-scaffold-commit: ([0-9a-f]{7,40})")
STAMP_LINES = 3
MEASURED = {*THRESHOLDS, "suppressions"}


def collect(root: Path, now: datetime | None = None) -> Snapshot:
    """Today's numbers of every Python MCP under `services/`."""
    services = {
        pyproject.parent.name: collect_service(root, pyproject.parent)
        for pyproject in sorted((root / "services").glob("*/pyproject.toml"))
    }
    return Snapshot(
        generated_at=(now or datetime.now(UTC)).isoformat(timespec="seconds"),
        commit=git.head(root),
        services=services,
    )


def collect_service(root: Path, service: Path) -> ServiceSnapshot:
    try:
        measurements = measure(service, package_name(service))
    except (OSError, KeyError, SyntaxError, ValueError) as error:
        return ServiceSnapshot(error=f"{type(error).__name__}: {error}")
    return ServiceSnapshot(
        measurements=measurements, budget=_recorded(service), scaffold=_scaffold(root, service)
    )


def _recorded(service: Path) -> Numbers:
    path = service / BUDGET
    if not path.is_file():
        return {}
    recorded = cast(dict[str, dict[str, object]], json.loads(path.read_text()))
    return {
        category: {
            name: value for name, value in recorded[category].items() if isinstance(value, int)
        }
        for category in MEASURED & recorded.keys()
    }


def _scaffold(root: Path, service: Path) -> Scaffold | None:
    files_by_sha = Counter(
        sha for path in git.tracked_files(root, service) if (sha := _stamped_commit(path))
    )
    if not files_by_sha:
        return None
    return Scaffold(
        stamps={
            sha: Stamp(files=files, ahead=git.commits_ahead(root, sha, SCAFFOLD_FOLDER))
            for sha, files in sorted(files_by_sha.items())
        }
    )


def _stamped_commit(path: Path) -> str | None:
    try:
        with path.open(encoding="utf-8") as handle:
            top = "".join(line for _, line in zip(range(STAMP_LINES), handle, strict=False))
    except OSError, UnicodeDecodeError:
        return None
    found = STAMP.search(top)
    return found.group(1) if found else None
