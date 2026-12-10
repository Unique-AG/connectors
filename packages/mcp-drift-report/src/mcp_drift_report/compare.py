from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from mcp_architecture.budget import THRESHOLDS, limit

from mcp_drift_report.models import Numbers, ServiceSnapshot, Snapshot


class Kind(StrEnum):
    GREW = "grew"
    SHRANK = "shrank"
    NEW_ABOVE_THRESHOLD = "new above threshold"
    BUDGET_RAISED = "budget raised"
    NEW_SUPPRESSION = "new suppression"
    SCAFFOLD_BEHIND = "scaffold lag"
    SERVICE_ADDED = "new MCP"
    SERVICE_REMOVED = "removed MCP"
    UNMEASURABLE = "not measurable"


@dataclass(frozen=True)
class Movement:
    service: str
    kind: Kind
    category: str = ""
    name: str = ""
    previous: int | None = None
    current: int | None = None
    detail: str = ""


def compare(previous: Snapshot, current: Snapshot) -> list[Movement]:
    """What moved from `previous` to `current`, grouped by MCP in name order."""
    movements: list[Movement] = []
    for name in sorted(previous.services.keys() | current.services.keys()):
        before, after = previous.services.get(name), current.services.get(name)
        if before is None:
            movements.append(Movement(name, Kind.SERVICE_ADDED))
        elif after is None:
            movements.append(Movement(name, Kind.SERVICE_REMOVED))
        else:
            movements.extend(_compare_service(name, before, after))
    return movements


def _compare_service(name: str, before: ServiceSnapshot, after: ServiceSnapshot) -> list[Movement]:
    if after.error and not before.error:
        return [Movement(name, Kind.UNMEASURABLE, detail=after.error)]
    if before.error or after.error:
        return []
    return [
        *_measurement_movements(name, before.measurements, after.measurements),
        *_raised_budgets(name, before.budget, after.budget),
        *_scaffold_movements(name, before, after),
    ]


def _measurement_movements(name: str, before: Numbers, after: Numbers) -> list[Movement]:
    movements: list[Movement] = []
    for category in sorted(before.keys() | after.keys()):
        entries_before, entries_after = before.get(category, {}), after.get(category, {})
        for entry in sorted(entries_before.keys() | entries_after.keys()):
            kind = _kind(category, entries_before.get(entry), entries_after.get(entry))
            if kind:
                movements.append(
                    Movement(
                        name,
                        kind,
                        category,
                        entry,
                        entries_before.get(entry),
                        entries_after.get(entry),
                    )
                )
    return movements


def _kind(category: str, previous: int | None, current: int | None) -> Kind | None:
    """A number below its default threshold moves unreported, since the budget is silent on it
    too. A suppression count has no threshold: each one is reported."""
    if previous == current:
        return None
    if category == "suppressions":
        return Kind.NEW_SUPPRESSION if (current or 0) > (previous or 0) else Kind.SHRANK
    threshold = THRESHOLDS[category]
    before, after = previous or 0, current or 0
    if max(before, after) <= threshold:
        return None
    if before <= threshold:
        return Kind.NEW_ABOVE_THRESHOLD
    return Kind.GREW if after > before else Kind.SHRANK


def _limit(recorded: Numbers, category: str, entry: str) -> int:
    return limit(cast(dict[str, dict[str, object]], recorded), category, entry)


def _raised_budgets(name: str, before: Numbers, after: Numbers) -> list[Movement]:
    return [
        Movement(
            name,
            Kind.BUDGET_RAISED,
            category,
            entry,
            _limit(before, category, entry),
            raised,
        )
        for category, entries in sorted(after.items())
        for entry in sorted(entries)
        if (raised := _limit(after, category, entry)) > _limit(before, category, entry)
    ]


def _scaffold_movements(
    name: str, before: ServiceSnapshot, after: ServiceSnapshot
) -> list[Movement]:
    if (before.scaffold is None) != (after.scaffold is None):
        detail = "now scaffolded" if after.scaffold else "no longer carries a scaffold stamp"
        return [Movement(name, Kind.SCAFFOLD_BEHIND, detail=detail)]
    if before.scaffold and after.scaffold:
        previous, current = before.scaffold.oldest_ahead, after.scaffold.oldest_ahead
        if previous != current:
            return [Movement(name, Kind.SCAFFOLD_BEHIND, previous=previous, current=current)]
    return []
