import fnmatch
import json
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

from pydantic import BaseModel, TypeAdapter

MAX_CANDIDATES = 5
WINDOW = timedelta(days=1)

# `fnmatch` lets `*` cross a `/`, so one pattern covers every service and package.
LOW_RISK = [
    "services/*/src/*/contexts/*/*",
    "services/*/tests/*",
    "packages/*/tests/*",
    "*/upstream/generated/*",
    "*.generated.*",
    "*/uv.lock",
    "uv.lock",
    "pnpm-lock.yaml",
    "*/Chart.lock",
]
# A contract a reviewer reads: a feature's `__init__.py` is its interface, and the two generated
# files record the budget and what a client sees.
CONTRACTS = [
    "*/contexts/*/__init__.py",
    "*/architecture_budget.generated.json",
    "*/tool_surface.generated.json",
]


class ChangedFile(BaseModel):
    path: str
    additions: int = 0
    deletions: int = 0


class Author(BaseModel):
    login: str = ""
    is_bot: bool = False


class PullRequest(BaseModel):
    number: int
    title: str
    url: str
    author: Author = Author()
    files: list[ChangedFile]

    @property
    def lines(self) -> int:
        return sum(file.additions + file.deletions for file in self.files)


@dataclass(frozen=True)
class Candidate:
    number: int
    title: str
    url: str
    files: int
    lines: int


def is_low_risk(path: str) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in LOW_RISK) and not any(
        fnmatch.fnmatchcase(path, pattern) for pattern in CONTRACTS
    )


def candidates(merged: list[PullRequest]) -> list[Candidate]:
    """Up to five pull requests whose every changed file is low risk by path, the largest first.
    A bot's pull request is skipped: a dependency bump has its own review."""
    eligible = [
        pull
        for pull in merged
        if pull.files and not pull.author.is_bot and all(is_low_risk(f.path) for f in pull.files)
    ]
    largest = sorted(eligible, key=lambda pull: (-pull.lines, pull.number))[:MAX_CANDIDATES]
    return [
        Candidate(pull.number, pull.title, pull.url, len(pull.files), pull.lines)
        for pull in largest
    ]


def read(path: Path) -> list[PullRequest]:
    return TypeAdapter(list[PullRequest]).validate_json(path.read_text())


def merged_since(now: datetime) -> list[PullRequest]:
    """The pull requests merged in the last day, from the `gh` CLI, which reads `GH_TOKEN`."""
    since = (now - WINDOW).strftime("%Y-%m-%dT%H:%M:%SZ")
    result = subprocess.run(
        [
            "gh",
            "pr",
            "list",
            "--state",
            "merged",
            "--search",
            f"merged:>={since}",
            "--limit",
            "100",
            "--json",
            "number,title,url,author,files",
        ],
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
    )
    return TypeAdapter(list[PullRequest]).validate_python(
        cast(list[object], json.loads(result.stdout))
    )
