import subprocess
from pathlib import Path

import pytest

PACKAGE = "kiosk"


def write(root: Path, name: str, text: str = "") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def commit(root: Path, message: str) -> str:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


def add_service(root: Path, name: str, stamp: str | None = None) -> Path:
    service = root / "services" / name
    header = (
        f"# mcp-scaffold-commit: {stamp}, timestamp: 2026-01-01T00:00:00+00:00\n" if stamp else ""
    )
    write(service, "pyproject.toml", f'{header}[project]\nname = "{name}"\n')
    for layer in ("mcp", "contexts", "shared"):
        write(service, f"src/{name.replace('-', '_')}/{layer}/__init__.py", "__all__ = []\n")
    write(service, f"src/{name.replace('-', '_')}/__init__.py")
    return service


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    write(tmp_path, "packages/mcp-scaffold/a.py", "a = 1\n")
    commit(tmp_path, "scaffold v1")
    return tmp_path
