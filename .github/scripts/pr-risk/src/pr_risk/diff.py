import re
import subprocess
from dataclasses import dataclass

_FILE_HEADER = re.compile(r"^diff --git a/(.+) b/(.+)$")
_HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True, slots=True)
class ChangedFile:
    path: str
    status: str
    added_lines: frozenset[int]
    added: int
    deleted: int

    @property
    def changed(self) -> int:
        return self.added + self.deleted


def run_git(*args: str) -> str:
    # `--no-ext-diff` and `--no-textconv` keep a diff from running a configured program.
    # The code under review is only ever read as text.
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def parse_diff(text: str) -> list[ChangedFile]:
    files: list[ChangedFile] = []
    path = ""
    status = "M"
    added_lines = set[int]()
    added = deleted = 0
    next_line = 0
    in_file = False
    in_hunk = False

    def finish() -> None:
        if in_file:
            files.append(ChangedFile(path, status, frozenset(added_lines), added, deleted))

    for line in text.splitlines():
        header = _FILE_HEADER.match(line)
        if header:
            finish()
            path, status, in_file = header.group(2), "M", True
            added_lines, added, deleted, next_line, in_hunk = set[int](), 0, 0, 0, False
        elif not in_file:
            continue
        elif line.startswith("new file mode"):
            status = "A"
        elif line.startswith("deleted file mode"):
            status = "D"
        elif hunk := _HUNK_HEADER.match(line):
            next_line, in_hunk = int(hunk.group(1)), True
        elif in_hunk and line.startswith("+"):
            added_lines.add(next_line)
            added += 1
            next_line += 1
        elif in_hunk and line.startswith(" "):
            next_line += 1
        elif in_hunk and line.startswith("-"):
            deleted += 1
    finish()
    return files


def merge_base(base: str, head: str) -> str:
    return run_git("merge-base", base, head).strip()


def changed_files(base: str, head: str) -> list[ChangedFile]:
    return parse_diff(
        run_git("diff", "-U0", "--no-renames", "--no-ext-diff", "--no-textconv", f"{base}...{head}")
    )


def read_at(revision: str, path: str) -> str | None:
    try:
        return run_git("show", f"{revision}:{path}")
    except subprocess.CalledProcessError:
        return None
