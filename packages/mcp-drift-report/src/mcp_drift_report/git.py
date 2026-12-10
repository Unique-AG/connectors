import subprocess
from pathlib import Path


def run(root: Path, *args: str) -> str | None:
    """The output of `git <args>` in `root`, or None when git exits non-zero."""
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=False, encoding="utf-8"
    )
    return result.stdout.strip() if result.returncode == 0 else None


def head(root: Path) -> str:
    sha = run(root, "rev-parse", "HEAD")
    assert sha, f"{root} is not a git repository with a commit"
    return sha


def tracked_files(root: Path, folder: Path) -> list[Path]:
    listed = run(root, "ls-files", "-z", "--", str(folder.relative_to(root))) or ""
    return [root / name for name in listed.split("\0") if name]


def commits_ahead(root: Path, sha: str, folder: str) -> int | None:
    """How many commits since `sha` touched `folder`, or None when the clone does not have `sha`."""
    count = run(root, "rev-list", "--count", f"{sha}..HEAD", "--", folder)
    return int(count) if count is not None else None
