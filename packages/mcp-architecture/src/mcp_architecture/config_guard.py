"""The check that an MCP keeps the ruff, basedpyright and import-linter configuration the
scaffold wrote. A difference passes only when `[[tool.mcp-architecture.allow]]` names it with a
reason."""

import json
import tomllib
from pathlib import Path
from typing import NamedTuple, cast

from mcp_architecture.contracts import render_importlinter

RUFF_EXTEND = "../../packages/mcp-architecture/src/mcp_architecture/code_style.toml"
PYRIGHT_EXTENDS = "../../packages/mcp-architecture/src/mcp_architecture/type_check.json"
RULE_LISTS = ("ignore", "extend-ignore", "exclude", "extend-exclude")
RULE_TABLES = ("per-file-ignores", "extend-per-file-ignores")
PYRIGHT_LISTS = ("ignore", "exclude")
SEVERITY = {"none": 0, "information": 1, "warning": 2, "error": 3}
CONFIG_FILES = ("ruff.toml", ".ruff.toml", "pyrightconfig.json", ".importlinter")
SCAFFOLDED_TESTS_ENVIRONMENT = (
    "tool.basedpyright.executionEnvironments[tests].reportPrivateUsage",
    "false",
)
BASELINE = Path(".basedpyright") / "baseline.json"
UNSEARCHED = {".venv", ".git", "node_modules"}
SHARED = Path(__file__).parent
FIX = (
    "Remove it and change the code instead. Never record an exception yourself: tell the user, "
    "who adds an entry to `[[tool.mcp-architecture.allow]]` in pyproject.toml with the setting, "
    "the value and a reason."
)


class Difference(NamedTuple):
    setting: str
    value: str
    message: str


def config_findings(root: Path, package: str) -> list[str]:
    """Each way the MCP at `root` loosens its check configuration, which no `allow` entry in
    its pyproject.toml records."""
    pyproject = tomllib.loads((root / "pyproject.toml").read_text())
    tool = _table(pyproject.get("tool"))
    differences = [
        *_ruff_differences(_table(tool.get("ruff"))),
        *_pyright_differences(_table(tool.get("basedpyright"))),
        *_importlinter_differences(tool.get("importlinter"), package),
        *_stray_config_files(root),
    ]
    allowed, malformed = _allowed(_table(tool.get("mcp-architecture")).get("allow"))
    findings = malformed
    for difference in differences:
        if (difference.setting, difference.value) not in allowed:
            findings.append(f"{difference.setting} {difference.message}\n{FIX}")
    found = {(difference.setting, difference.value) for difference in differences}
    findings.extend(
        f"`[[tool.mcp-architecture.allow]]` allows {setting} = {value!r}, which the "
        "configuration no longer has. Remove the entry."
        for setting, value in sorted(allowed - found)
    )
    return findings


def _table(value: object) -> dict[str, object]:
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


def _items(value: object) -> list[object]:
    return cast(list[object], value) if isinstance(value, list) else []


def _allowed(entries: object) -> tuple[set[tuple[str, str]], list[str]]:
    allowed: set[tuple[str, str]] = set()
    malformed: list[str] = []
    for entry in map(_table, _items(entries)):
        setting, value, reason = entry.get("setting"), entry.get("value"), entry.get("reason")
        if (
            isinstance(setting, str)
            and isinstance(value, str)
            and isinstance(reason, str)
            and reason.strip()
        ):
            allowed.add((setting, value))
        else:
            malformed.append(
                f"An entry of `[[tool.mcp-architecture.allow]]` needs a `setting`, a `value` "
                f"and a non-empty `reason`, all strings: {entry}"
            )
    return allowed, malformed


def _ruff_differences(ruff: dict[str, object]) -> list[Difference]:
    shared = tomllib.loads((SHARED / "code_style.toml").read_text())
    differences: list[Difference] = []
    if ruff.get("extend") != RUFF_EXTEND:
        differences.append(
            Difference(
                "tool.ruff.extend",
                str(ruff.get("extend")),
                f'must be "{RUFF_EXTEND}", the code style every MCP keeps.',
            )
        )
    line_length = ruff.get("line-length")
    if isinstance(line_length, int) and line_length > cast(int, shared["line-length"]):
        differences.append(
            Difference(
                "tool.ruff.line-length",
                str(line_length),
                f"is longer than the {shared['line-length']} characters of code_style.toml.",
            )
        )
    for path, table in (("tool.ruff", ruff), ("tool.ruff.lint", _table(ruff.get("lint")))):
        differences.extend(_ruff_table_differences(path, table))
    return differences


def _ruff_table_differences(path: str, table: dict[str, object]) -> list[Difference]:
    differences = [
        Difference(f"{path}.{key}", str(item), f"lists {item!r}, which loosens code_style.toml.")
        for key in RULE_LISTS
        for item in _items(table.get(key))
    ]
    for key in RULE_TABLES:
        for glob, rules in _table(table.get(key)).items():
            differences.extend(
                Difference(
                    f"{path}.{key}",
                    f"{glob}: {rule}",
                    f"turns off {rule} for {glob}, which loosens code_style.toml.",
                )
                for rule in _items(rules)
            )
    if "select" in table:
        differences.append(
            Difference(
                f"{path}.select",
                "select",
                "replaces the rules of code_style.toml. Add rules with `extend-select`.",
            )
        )
    return differences


def _pyright_differences(pyright: dict[str, object]) -> list[Difference]:
    shared = cast(dict[str, object], json.loads((SHARED / "type_check.json").read_text()))
    differences: list[Difference] = []
    if pyright.get("extends") != PYRIGHT_EXTENDS:
        differences.append(
            Difference(
                "tool.basedpyright.extends",
                str(pyright.get("extends")),
                f'must be "{PYRIGHT_EXTENDS}", the type check every MCP keeps.',
            )
        )
    mode = pyright.get("typeCheckingMode", shared["typeCheckingMode"])
    if mode != shared["typeCheckingMode"]:
        differences.append(
            Difference(
                "tool.basedpyright.typeCheckingMode",
                str(mode),
                f"must be {shared['typeCheckingMode']!r}, as in type_check.json.",
            )
        )
    differences.extend(_report_differences("tool.basedpyright", pyright, shared))
    for key in PYRIGHT_LISTS:
        differences.extend(
            Difference(f"tool.basedpyright.{key}", str(item), f"lists {item!r}, which hides code.")
            for item in _items(pyright.get(key))
        )
    if "include" in pyright:
        listed = _items(pyright["include"])
        differences.extend(
            Difference(
                "tool.basedpyright.include",
                folder,
                f"does not list {folder!r}, so its code is not checked.",
            )
            for folder in ("src", "tests")
            if folder not in listed
        )
    for environment in map(_table, _items(pyright.get("executionEnvironments"))):
        root = str(environment.get("root"))
        differences.extend(
            _report_differences(
                f"tool.basedpyright.executionEnvironments[{root}]", environment, shared
            )
        )
    return [
        difference
        for difference in differences
        if (difference.setting, difference.value) != SCAFFOLDED_TESTS_ENVIRONMENT
    ]


def _severity(value: object) -> int:
    if isinstance(value, bool):
        return SEVERITY["error"] if value else SEVERITY["none"]
    return SEVERITY.get(str(value), -1)


def _report_differences(
    path: str, table: dict[str, object], shared: dict[str, object]
) -> list[Difference]:
    """The reports `table` sets below what the shared type check sets, which is `error` for
    one it leaves out, since its mode is `all`."""
    return [
        Difference(
            f"{path}.{key}",
            json.dumps(value),
            f"is below {shared.get(key, 'error')!r}, which type_check.json sets.",
        )
        for key, value in table.items()
        if key.startswith("report") and _severity(value) < _severity(shared.get(key, "error"))
    ]


def _importlinter_differences(table: object, package: str) -> list[Difference]:
    expected = _table(
        _table(tomllib.loads(render_importlinter(package)).get("tool")).get("importlinter")
    )
    found = _table(table)
    differences = [
        Difference(
            "tool.importlinter", key, f"{key} differs from mcp_architecture.render_importlinter."
        )
        for key in sorted((expected.keys() | found.keys()) - {"contracts"})
        if expected.get(key) != found.get(key)
    ]
    kept = _contracts(expected)
    own = _contracts(found)
    for name in sorted(kept.keys() | own.keys()):
        if name not in own:
            note = "is missing, and every MCP keeps it."
        elif name not in kept:
            note = "is not one of the contracts every MCP keeps."
        elif kept[name] != own[name]:
            note = "differs from mcp_architecture.render_importlinter."
        else:
            continue
        differences.append(
            Difference("tool.importlinter", f"contract: {name}", f'contract "{name}" {note}')
        )
    return differences


def _contracts(table: dict[str, object]) -> dict[str, dict[str, object]]:
    return {str(_table(c).get("name")): _table(c) for c in _items(table.get("contracts"))}


def _stray_config_files(root: Path) -> list[Difference]:
    """A file ruff, basedpyright or import-linter reads before the `pyproject.toml` table."""
    strays = [name for name in CONFIG_FILES if (root / name).is_file()]
    if (root / BASELINE).is_file():
        strays.append(str(BASELINE))
    for folder, folders, files in root.walk():
        folders[:] = [name for name in folders if name not in UNSEARCHED]
        strays.extend(
            str((folder / name).relative_to(root))
            for name in ("ruff.toml", ".ruff.toml")
            if name in files and folder != root
        )
    return [
        Difference(
            "config file", path, f"{path} configures a tool apart from the pyproject.toml tables."
        )
        for path in strays
    ]
