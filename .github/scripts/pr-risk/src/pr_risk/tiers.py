from dataclasses import dataclass
from typing import Protocol

from pr_risk.config import Config
from pr_risk.diff import ChangedFile
from pr_risk.globs import matches, matching_pattern
from pr_risk.jsonish import as_dict, parse_toml

PYPROJECT = "pyproject.toml"


class Revisions(Protocol):
    def head(self, path: str) -> str | None: ...

    def base(self, path: str) -> str | None: ...


@dataclass(frozen=True, slots=True)
class Classified:
    file: ChangedFile
    tier: str
    reason: str


def service_of(path: str) -> str | None:
    parts = path.split("/")
    return parts[1] if len(parts) > 2 and parts[0] == "services" else None


def is_python_service(path: str, revisions: Revisions) -> bool:
    service = service_of(path)
    if service is None:
        return False
    manifest = f"services/{service}/{PYPROJECT}"
    return revisions.head(manifest) is not None or revisions.base(manifest) is not None


def _table(data: dict[str, object], dotted: str) -> object:
    node: object = data
    for key in dotted.split("."):
        node = as_dict(node).get(key)
    return node


def _parse(text: str | None) -> dict[str, object]:
    return parse_toml(text) if text is not None else {}


def changed_read_tables(config: Config, head: str | None, base: str | None) -> list[str]:
    head_data, base_data = _parse(head), _parse(base)
    return [
        table
        for table in config.pyproject_read_tables
        if _table(head_data, table) != _table(base_data, table)
    ]


def has_critical_marker(config: Config, text: str | None) -> bool:
    if text is None:
        return False
    header = text.splitlines()[: config.marker_header_lines]
    return any(line.strip() == config.marker_line for line in header)


def classify(file: ChangedFile, config: Config, revisions: Revisions) -> Classified:
    path = file.path
    python_service = is_python_service(path, revisions)
    if path.endswith(".py") and (
        has_critical_marker(config, revisions.head(path))
        or has_critical_marker(config, revisions.base(path))
    ):
        return Classified(file, "read", f"marked `{config.marker_line}`")
    if python_service and path == f"services/{service_of(path)}/{PYPROJECT}":
        tables = changed_read_tables(config, revisions.head(path), revisions.base(path))
        if tables:
            return Classified(file, "read", "changes " + ", ".join(f"`[{t}]`" for t in tables))
        return Classified(file, "trust CI", "no watched table of pyproject.toml changed")
    for rule in config.path_rules:
        if rule.python_service_only and not python_service:
            continue
        pattern = matching_pattern(path, rule.patterns)
        if pattern:
            return Classified(file, rule.tier, f"matches `{pattern}`")
    return Classified(file, "trust CI", "everything else")


def is_uncounted(path: str, config: Config) -> bool:
    return any(matches(path, pattern) for pattern in config.uncounted_patterns)
