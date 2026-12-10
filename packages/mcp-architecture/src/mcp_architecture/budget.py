"""The architecture budget: how wide, long and suppressed an MCP may get, which only ratchets down.

`tests/architecture_budget.generated.json` records what is above a default threshold. A number
above its budget fails `poe architecture`, one below it passes, and `poe budget` records the
current numbers.
"""

import ast
import io
import json
import re
import sys
import tokenize
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import cast

BUDGET = Path("tests") / "architecture_budget.generated.json"

THRESHOLDS = {
    "exports": 30,
    "module_lines": 400,
    "feature_lines": 1000,
    "tool_lines": 150,
}
SUPPRESSIONS = {
    "noqa": re.compile(r"#\s*noqa\b"),
    "pyright_ignore": re.compile(r"#\s*pyright:\s*ignore\b"),
    "type_ignore": re.compile(r"#\s*type:\s*ignore\b"),
}
IGNORE_IMPORTS = "ignore_imports"
FILE_LEVEL_PYRIGHT = re.compile(r"#\s*pyright:(?!\s*ignore\b)")
FILE_LEVEL_RUFF = re.compile(r"#\s*ruff:\s*(noqa|disable)\b")
TOLERATED = "tolerated"
NESTED_FOLDERS = "nested_folders"
FILE_LEVEL_COMMENTS = "file_level_comments"

Measurements = dict[str, dict[str, int]]


def main() -> None:
    """Record the budget of the MCP in the current folder, then exit with 1 if it breaks a
    structural rule, since recording does not tolerate one."""
    root = Path.cwd()
    package = _package_name(root)
    record_budget(root, package)
    findings = structure_findings(root, package)
    print("\n\n".join(findings) if findings else f"Recorded {BUDGET}.")
    sys.exit(1 if findings else 0)


def budget_findings(root: Path, package: str) -> list[str]:
    """Each number of the MCP at `root` above its budget, and each nested folder or file-level
    suppression the budget does not tolerate."""
    path = root / BUDGET
    if not path.is_file():
        return [f"{BUDGET} is missing. Run `uv run poe budget`."]
    recorded = _read(path)
    measured = measure(root, package)
    findings = [
        f"{category} {name} is {value}, over its budget of {limit}."
        for category, entries in measured.items()
        for name, value in sorted(entries.items())
        if value > (limit := _limit(recorded, category, name))
    ]
    if findings:
        findings.append(
            "Split the module or narrow the interface until each number is within its budget. "
            f"Default thresholds: {THRESHOLDS}. A suppression is for a line that cannot comply, "
            f"with the reason beside it. If a reviewer should accept the growth, run "
            f"`uv run poe budget` and commit {BUDGET}: its diff is what a reviewer reads."
        )
    return [*findings, *structure_findings(root, package)]


def record_budget(root: Path, package: str) -> None:
    """Write what is above a default threshold, every suppression count and the tolerated
    structure that still applies."""
    measured = measure(root, package)
    budget: dict[str, object] = {
        category: {
            name: value for name, value in sorted(entries.items()) if _recorded(category, value)
        }
        for category, entries in measured.items()
    }
    tolerated = _tolerated(root)
    still_broken = {
        NESTED_FOLDERS: sorted(_nested_folders(root, package) & set(tolerated[NESTED_FOLDERS])),
        FILE_LEVEL_COMMENTS: sorted(
            _file_level_comments(root) & set(tolerated[FILE_LEVEL_COMMENTS])
        ),
    }
    if any(still_broken.values()):
        budget[TOLERATED] = {key: value for key, value in still_broken.items() if value}
    (root / BUDGET).write_text(json.dumps(budget, indent=2, sort_keys=True) + "\n")


def measure(root: Path, package: str) -> Measurements:
    """The interface widths, line counts and suppression counts of the MCP at `root`."""
    source = root / "src" / package
    modules = {
        path.relative_to(source).as_posix(): _code_lines(path) for path in _python_files(source)
    }
    return {
        "exports": _exports(source),
        "module_lines": modules,
        "feature_lines": _feature_lines(source, modules),
        "tool_lines": {
            name: lines for name, lines in modules.items() if name.startswith("mcp/tools/")
        },
        "suppressions": _suppressions(root),
    }


def structure_findings(root: Path, package: str) -> list[str]:
    """Where `contexts/` or a tool folder nests, and each file-level `# pyright:`,
    `# ruff: noqa` or `# ruff: disable` outside `upstream/generated/`, that the budget does not
    tolerate."""
    tolerated = _tolerated(root)
    findings: list[str] = []
    if nested := sorted(_nested_folders(root, package) - set(tolerated[NESTED_FOLDERS])):
        findings.append(
            f"`contexts/` is flat and a tool folder does not nest. Move the code of these up to "
            f"a feature or a tool, or give it a feature of its own: {nested}"
        )
    if comments := sorted(_file_level_comments(root) - set(tolerated[FILE_LEVEL_COMMENTS])):
        findings.append(
            "No file changes its own type check or turns a lint rule off beyond one line. "
            "Remove these and fix the code, or put `# noqa: <rule>` or `# pyright: ignore[<rule>]` "
            f"with the reason on the one line that cannot comply: {comments}"
        )
    return findings


def _package_name(root: Path) -> str:
    pyproject = cast(
        dict[str, dict[str, object]], tomllib.loads((root / "pyproject.toml").read_text())
    )
    return str(pyproject["project"]["name"]).replace("-", "_")


def _read(path: Path) -> dict[str, dict[str, object]]:
    return cast(dict[str, dict[str, object]], json.loads(path.read_text()))


def _tolerated(root: Path) -> dict[str, list[str]]:
    path = root / BUDGET
    tolerated = _read(path).get(TOLERATED, {}) if path.is_file() else {}
    return {
        key: [str(entry) for entry in cast(list[object], tolerated.get(key, []))]
        for key in (NESTED_FOLDERS, FILE_LEVEL_COMMENTS)
    }


def _limit(recorded: dict[str, dict[str, object]], category: str, name: str) -> int:
    entry = recorded.get(category, {}).get(name)
    if isinstance(entry, int):
        return entry
    return 0 if category == "suppressions" else THRESHOLDS[category]


def _recorded(category: str, value: int) -> bool:
    return category == "suppressions" or value > THRESHOLDS[category]


def _python_files(folder: Path) -> Iterator[Path]:
    for path in sorted(folder.rglob("*.py")):
        if "generated" not in path.parts and "__pycache__" not in path.parts:
            yield path


def _code_lines(path: Path) -> int:
    return sum(
        1
        for line in path.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )


def _exports(source: Path) -> dict[str, int]:
    layers = [folder for folder in source.iterdir() if folder.is_dir()]
    features = [folder for folder in (source / "contexts").glob("*") if folder.is_dir()]
    return {
        init.relative_to(source).as_posix(): _exported_names(init)
        for folder in [*layers, *features]
        if (init := folder / "__init__.py").is_file()
    }


def _exported_names(init: Path) -> int:
    names: set[str] = set()
    for node in ast.parse(init.read_text()).body:
        if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Name) and target.id == "__all__" for target in targets):
                names.update(_string_elements(node.value))
    return len(names)


def _string_elements(value: ast.expr | None) -> list[str]:
    if not isinstance(value, ast.List | ast.Tuple | ast.Set):
        return []
    return [
        element.value
        for element in value.elts
        if isinstance(element, ast.Constant) and isinstance(element.value, str)
    ]


def _feature_lines(source: Path, modules: dict[str, int]) -> dict[str, int]:
    features = [folder.name for folder in (source / "contexts").glob("*") if folder.is_dir()]
    return {
        f"contexts/{feature}": sum(
            lines for name, lines in modules.items() if name.startswith(f"contexts/{feature}/")
        )
        for feature in features
        if (source / "contexts" / feature / "__init__.py").is_file()
    }


def _comments(path: Path) -> Iterator[tokenize.TokenInfo]:
    tokens = tokenize.generate_tokens(io.StringIO(path.read_text()).readline)
    return (token for token in tokens if token.type == tokenize.COMMENT)


def _suppressions(root: Path) -> dict[str, int]:
    counts = dict.fromkeys([*SUPPRESSIONS, IGNORE_IMPORTS], 0)
    for folder in ("src", "tests", "evals"):
        for path in _python_files(root / folder):
            for comment in _comments(path):
                for name, pattern in SUPPRESSIONS.items():
                    counts[name] += len(pattern.findall(comment.string))
    pyproject = cast(dict[str, object], tomllib.loads((root / "pyproject.toml").read_text()))
    importlinter = cast(
        dict[str, object],
        cast(dict[str, object], pyproject.get("tool", {})).get("importlinter", {}),
    )
    for contract in cast(list[dict[str, object]], importlinter.get("contracts", [])):
        counts[IGNORE_IMPORTS] += len(cast(list[object], contract.get(IGNORE_IMPORTS, [])))
    return counts


def _nested_folders(root: Path, package: str) -> set[str]:
    source = root / "src" / package
    nested: set[str] = set()
    for folder, deepest in ((source / "contexts", 3), (source / "mcp" / "tools", 2)):
        for path in _python_files(folder):
            if len(path.relative_to(folder).parts) > deepest:
                nested.add(path.parent.relative_to(source).as_posix())
    return nested


def _file_level_comments(root: Path) -> set[str]:
    found: set[str] = set()
    for folder in ("src", "tests", "evals"):
        for path in sorted((root / folder).rglob("*.py")):
            if _in_upstream_generated(path.relative_to(root)):
                continue
            for comment in _comments(path):
                if FILE_LEVEL_PYRIGHT.match(comment.string) or FILE_LEVEL_RUFF.match(
                    comment.string
                ):
                    found.add(path.relative_to(root).as_posix())
    return found


def _in_upstream_generated(path: Path) -> bool:
    return any(
        first == "upstream" and second == "generated"
        for first, second in zip(path.parts, path.parts[1:], strict=False)
    )
