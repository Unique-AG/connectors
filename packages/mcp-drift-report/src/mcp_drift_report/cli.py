import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from mcp_drift_report import pull_requests
from mcp_drift_report.collect import collect
from mcp_drift_report.compare import compare
from mcp_drift_report.models import SNAPSHOT_VERSION, Snapshot
from mcp_drift_report.render import render_report


def main(argv: list[str] | None = None) -> None:
    """Write the snapshot of today's numbers and the Markdown report of what moved since the
    snapshot of the previous run."""
    args = _parser().parse_args(argv, namespace=Arguments())
    now = datetime.now(UTC)
    current = collect(args.root, now)
    previous, baseline = _previous(args.previous)
    movements = compare(previous, current) if previous else []
    candidates = pull_requests.candidates(_merged(args, now))
    report = render_report(current, movements, candidates, baseline, previous)
    if args.snapshot:
        args.snapshot.write_text(current.model_dump_json(indent=2) + "\n")
    if args.report:
        args.report.write_text(report)
    else:
        sys.stdout.write(report)


class Arguments(argparse.Namespace):
    root: Path = Path.cwd()
    previous: Path | None = None
    snapshot: Path | None = None
    report: Path | None = None
    pull_requests: Path | None = None
    no_pull_requests: bool = False


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="drift-report", description=main.__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="the repository root")
    parser.add_argument("--previous", type=Path, help="the snapshot of the previous run")
    parser.add_argument("--snapshot", type=Path, help="where to write today's snapshot")
    parser.add_argument("--report", type=Path, help="where to write the report, stdout if omitted")
    audit = parser.add_mutually_exclusive_group()
    audit.add_argument(
        "--pull-requests",
        type=Path,
        help="merged pull requests as `gh pr list --json` JSON, instead of asking GitHub",
    )
    audit.add_argument("--no-pull-requests", action="store_true", help="skip the spot-audit list")
    return parser


def _previous(path: Path | None) -> tuple[Snapshot | None, str | None]:
    if path is None or not path.is_file():
        return None, "missing"
    try:
        snapshot = Snapshot.model_validate_json(path.read_text())
    except ValidationError, OSError:
        return None, "unreadable"
    return (snapshot, None) if snapshot.version == SNAPSHOT_VERSION else (None, "unreadable")


def _merged(args: Arguments, now: datetime) -> list[pull_requests.PullRequest]:
    if args.no_pull_requests:
        return []
    if args.pull_requests:
        return pull_requests.read(args.pull_requests)
    return pull_requests.merged_since(now)
