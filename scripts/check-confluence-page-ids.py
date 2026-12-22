"""Fail when md2conf would publish a Markdown file that names no Confluence page.

Runs inside the md2conf image, so it skips the same files as `.mdignore` does at publish time.
"""

import os
import sys
from collections.abc import Iterator
from pathlib import Path

from md2conf.matcher import Matcher, MatcherOptions
from md2conf.scanner import Scanner


def published_markdown(directory: Path) -> Iterator[Path]:
    matcher = Matcher(MatcherOptions(source=".mdignore", extension="md"), directory)
    for entry in sorted(os.scandir(directory), key=lambda entry: entry.name):
        if matcher.is_excluded(entry):
            continue
        if entry.is_dir():
            yield from published_markdown(Path(entry.path))
        elif entry.is_file():
            yield Path(entry.path)


def main(docs_paths: list[str]) -> int:
    scanner = Scanner()
    missing = [
        path
        for docs_path in docs_paths
        for path in published_markdown(Path(docs_path))
        if scanner.read(path).properties.page_id is None
    ]
    for path in missing:
        print(
            f"::error file={path}::{path} has no confluence-page-id. Add the id of its Confluence"
            " page, or add its name to the .mdignore file of its folder."
        )
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
