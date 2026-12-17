import subprocess
from pathlib import Path

import pytest

from pr_risk.cli import main


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def write(repo: Path, path: str, text: str) -> None:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    write(tmp_path, "services/demo-mcp/pyproject.toml", "[project]\nname = 'demo'\n")
    write(tmp_path, "services/demo-mcp/src/demo_mcp/contexts/a.py", "x = 1\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "checkout", "-qb", "feature")
    write(tmp_path, "services/demo-mcp/src/demo_mcp/contexts/a.py", "import requests\nx = 1\n")
    write(tmp_path, ".github/workflows/w.yaml", "name: w\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "head")
    git(tmp_path, "checkout", "-q", "main")
    write(tmp_path, "unrelated.txt", "later work on main\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "main moves on")
    return tmp_path


def test_the_comment_covers_what_the_pull_request_changed_only(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(repo)
    assert main(["--base", "main", "--head", "feature"]) == 0
    out = capsys.readouterr().out
    assert "## Review risk: HIGH" in out
    assert "`.github/workflows/w.yaml`" in out
    assert "HTTP client outside `upstream/`" in out
    assert "services/demo-mcp/src/demo_mcp/contexts/a.py:1" in out
    assert "unrelated.txt" not in out
