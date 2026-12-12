from dataclasses import dataclass
from typing import final

from pr_risk.config import LEVELS, Config
from pr_risk.diff import ChangedFile, changed_files, merge_base, read_at
from pr_risk.globs import matches
from pr_risk.pyproject_risks import detect_pyproject_risks
from pr_risk.risks import Risk, detect_new_migration, detect_python_risks
from pr_risk.surface import DescriptionChange, description_changes, tool_risks
from pr_risk.tiers import (
    PYPROJECT,
    Classified,
    Revisions,
    classify,
    is_python_service,
    is_uncounted,
)


@dataclass(frozen=True, slots=True)
class Analysis:
    tier: str
    classified: list[Classified]
    risks: list[Risk]
    description_changes: list[DescriptionChange]
    trust_ci_lines: int
    split_warning: bool


@final
class GitRevisions:
    def __init__(self, base: str, head: str) -> None:
        self._base: str = merge_base(base, head)
        self._head: str = head

    def head(self, path: str) -> str | None:
        return read_at(self._head, path)

    def base(self, path: str) -> str | None:
        return read_at(self._base, path)


def _raise(tier: str, level: str) -> str:
    return level if LEVELS.index(level) > LEVELS.index(tier) else tier


def _risks_of(file: ChangedFile, config: Config, revisions: Revisions) -> list[Risk]:
    if not is_python_service(file.path, revisions):
        return []
    head = revisions.head(file.path)
    base = revisions.base(file.path)
    risks = detect_new_migration(file.path, file.status)
    if file.path.endswith(".py") and head is not None:
        risks += detect_python_risks(file.path, head, file.added_lines, config)
    if file.path.endswith(f"/{PYPROJECT}") and file.path.count("/") == 2:
        risks += detect_pyproject_risks(file.path, head, base)
    if any(matches(file.path, pattern) for pattern in config.surface_patterns):
        risks += tool_risks(file.path, head, base)
    return risks


def _changes_of(file: ChangedFile, config: Config, revisions: Revisions) -> list[DescriptionChange]:
    if not any(matches(file.path, pattern) for pattern in config.surface_patterns):
        return []
    return description_changes(file.path, revisions.head(file.path), revisions.base(file.path))


def _tier_of(classified: list[Classified], risks: list[Risk], config: Config) -> str:
    tier = config.read_floor if any(c.tier == "read" for c in classified) else "low"
    for risk in risks:
        tier = _raise(tier, config.risk_levels[risk.kind])
    return tier


def analyze(files: list[ChangedFile], config: Config, revisions: Revisions) -> Analysis:
    classified = [classify(file, config, revisions) for file in files]
    risks = [risk for file in files for risk in _risks_of(file, config, revisions)]
    trust_ci_lines = sum(
        c.file.changed
        for c in classified
        if c.tier == "trust CI" and not is_uncounted(c.file.path, config)
    )
    reads_files = any(c.tier == "read" for c in classified)
    return Analysis(
        tier=_tier_of(classified, risks, config),
        classified=classified,
        risks=sorted(risks, key=lambda r: (r.path, r.line, r.kind)),
        description_changes=[c for f in files for c in _changes_of(f, config, revisions)],
        trust_ci_lines=trust_ci_lines,
        split_warning=reads_files and trust_ci_lines > config.max_trust_ci_lines,
    )


def analyze_range(base: str, head: str, config: Config) -> Analysis:
    return analyze(changed_files(base, head), config, GitRevisions(base, head))
